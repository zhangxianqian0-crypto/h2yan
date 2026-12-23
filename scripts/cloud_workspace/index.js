const { createServer } = require("node:http");
const { isIP } = require("node:net");
const { randomBytes, createHash, timingSafeEqual } = require("node:crypto");
const fs = require("node:fs"),
  path = require("node:path");
const {
  apply,
  assert,
  fields,
  version,
  progress,
  status,
  stamp,
  book,
  outline,
  text,
} = require("./operations");
const token = () => randomBytes(32).toString("hex");
const hash = (x) => createHash("sha256").update(x).digest("hex");
const same = (v, h) =>
  typeof h === "string" &&
  /^[a-f0-9]{64}$/.test(h) &&
  timingSafeEqual(Buffer.from(hash(v)), Buffer.from(h));
const errors = {
  unavailable: [503, "服务暂时无法连接，请稍后再试。"],
  invalid: [422, "请核对操作和输入内容。"],
  expired: [410, "访问权限已到期，请联系管理员。"],
  login: [401, "邀请码不正确，请重新核对。"],
  session: [401, "请重新登录。"],
  limited: [429, "登录尝试过多，请在十五分钟后再试。"],
  denied: [403, "无法访问此报告或文件。"],
  source: [403, "请从当前工作台页面操作。"],
  size: [413, "内容过长。"],
  stale: [409, "内容或版本已变化，请刷新核对。"],
  limit: [429, "已达到使用上限，请联系管理员。"],
  busy: [409, "请等待当前任务结束。"],
  export: [409, "导出未完成，请刷新核对版本后重试。"],
};
async function remote(p) {
  assert(process.env.WORK_RPC_URL?.startsWith("https://") && process.env.WORK_DB, "unavailable");
  const r = await fetch(
    process.env.WORK_RPC_URL,
    {
      method: "POST",
      redirect: "error",
      headers: {
        "Content-Type": "application/json",
        Authorization: "Bearer " + process.env.WORK_DB,
      },
      body: JSON.stringify({ p }),
      signal: AbortSignal.timeout(5000),
    },
  );
  assert(r.ok, "unavailable");
  return r.json();
}
async function worker(rpc, p) {
  if (p.op === "claim") {
    fields(p, "op");
    const lease = token();
    const x = await rpc({ op: "claim", lease: hash(lease) });
    if (x.empty) return { empty: true };
    const d = x.data,
      j = d.job;
    const payload = { id: d.summary.id, lease, kind: j.kind, lost: x.lost };
    if (x.lost) return payload;
    if (j.kind === "export") payload.book = book(d);
    else if (j.kind === "outline") payload.description = d.summary.description;
    else {
      payload.description = d.summary.description;
      payload.result = d.result;
      if (j.kind === "chapter") payload.n = j.n;
      else {
        payload.input = j.input;
        payload.progress = progress(d);
      }
    }
    return payload;
  }
  fields(p, "op id lease value error");
  assert(
    p.op === "finish" &&
      /^[a-f0-9]{32}$/.test(p.id) &&
      typeof p.lease === "string" &&
      p.lease.length === 64,
  );
  const scope = { id: p.id, lease: hash(p.lease) };
  const { data: d, seq } = await rpc({ op: "leased", ...scope });
  const job = d.job,
    v = p.value,
    s = d.summary;
  delete d.job;
  const error = p.error
    ? ["INTERRUPTED", "REFERENCE", "QUALITY", "TIMEOUT"].includes(p.error)
      ? p.error
      : "LOCAL_MODEL"
    : null;
  const finish = { op: "finish", ...scope, data: d, seq };
  if (job.kind === "outline") {
    s.status = error ? "failed" : "ready";
    d.error = error;
    if (!error) {
      outline(v.chapters, true);
      assert(
        ["name", "client", "scale", "location", "technology"].every((k) =>
          text(v.info[k]),
        ),
      );
      d.result = v;
      if (v.info.name !== "待补充") s.name = v.info.name;
    }
  } else if (job.kind === "chapter") {
    const c = d.chapters[job.n - 1];
    if (error) {
      c.state = c.version ? "done" : "failed";
      c.error = error;
    } else {
      assert(v.length === d.result.chapters[c.n - 1].items.length);
      version(c, v, false);
    }
    const next = d.chapters.find((ch) => ch.state === "queued");
    if (next) {
      next.state = "running";
      d.job = { kind: "chapter", n: next.n };
    }
  } else if (job.kind === "export") {
    if (!error && d.chapters.every((c, i) => c.version === job.versions[i])) {
      assert(typeof v === "string" && v.length <= 360000);
      const buf = Buffer.from(v, "base64");
      assert(
        buf.length >= 1024 &&
          buf.toString("base64") === v &&
          buf.readUInt32LE(0) === 0x04034b50 &&
          buf.includes(Buffer.from("word/document.xml")) &&
          buf.includes(Buffer.from("[Content_Types].xml")) &&
          !buf.includes(Buffer.from("vbaProject.bin")),
      );
      finish.content = v;
      finish.fid = job.ticket;
      d.files.unshift({
        id: job.ticket,
        created: stamp(),
        filename:
          (s.name.replace(/[^\p{L}\p{N}_-]/gu, "").slice(0, 40) || "项目") +
          "-可研初稿-" +
          job.ticket.slice(0, 8) +
          ".docx",
        characters: book(d).characters,
        versions: job.versions,
      });
    }
  } else if (job.kind === "assistant") {
    const task = d.tasks[0];
    task.state = error ? "failed" : "ready";
    task.error = error;
    task.output = error ? null : v;
  } else throw Error("invalid");
  status(d);
  return rpc(finish);
}
function server(config, run = remote, folder = __dirname) {
  const asset = (name) => fs.readFileSync(path.join(folder, name), "utf8");
  const js = asset("app.js").replace(/<\/script/gi, "<\\/script"),
    css = asset("app.css");
  const rpc = async (p) => {
    const data = await run(p);
    if (data.error) throw Error(data.error);
    return data;
  };
  const cookie = (v, n) =>
    "__Host-h2work=" +
    v +
    "; Secure; HttpOnly; Path=/; SameSite=Strict; Max-Age=" +
    n;
  return createServer(async (req, res) => {
    const h = req.headers;
    res.setHeader("Content-Type", "application/json; charset=utf-8");
    res.setHeader("Cache-Control", "no-store, private");
    res.setHeader("Referrer-Policy", "no-referrer");
    res.setHeader("X-Content-Type-Options", "nosniff");
    res.setHeader("X-Frame-Options", "DENY");
    try {
      assert(Date.now() < Number(config.WORK_STOP) * 1000, "expired");
      if (req.method === "GET") {
        const nonce = token();
        res.setHeader(
          "Content-Security-Policy",
          "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; connect-src 'self'; img-src data:; style-src 'unsafe-inline'; script-src 'nonce-" +
            nonce +
            "'",
        );
        res.setHeader("Content-Type", "text/html; charset=utf-8");
        return res.end(
          '<!doctype html><html lang="zh-CN" data-work-release="5"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>氢研 · 氢能可研报告工作台</title><style>' +
            css +
            '</style><body><div id="root"></div><script type="module" nonce="' +
            nonce +
            '">' +
            js +
            "</script></body></html>",
        );
      }
      assert(
        req.method === "POST" &&
          h["content-type"]?.split(";")[0] === "application/json",
        "source",
      );
      const machine = same(h["x-h2-worker"] || "", config.WORK_MAC);
      const chunks = [];
      let length = 0;
      for await (const chunk of req) {
        length += chunk.length;
        assert(length <= (machine ? 400000 : 265000), "size");
        chunks.push(chunk);
      }
      let p;
      try {
        p = JSON.parse(Buffer.concat(chunks));
      } catch {
        throw Error("invalid");
      }
      assert(p && typeof p === "object");
      if (machine) return res.end(JSON.stringify(await worker(rpc, p)));
      assert(
        h.origin === config.WORK_ORIGIN &&
          h["x-h2-workspace"] === "1" &&
          (!h["sec-fetch-site"] || h["sec-fetch-site"] === "same-origin"),
        "source",
      );
      fields(p, "op method path data view key");
      assert(p.op === "request");
      const raw =
        h.cookie?.match(/(?:^|;\s*)__Host-h2work=([a-f0-9]{64})(?:;|$)/)?.[1] ||
        "";
      const sid = hash(raw),
        view = hash("view:" + raw);
      function profile(user, v) {
        return {
          name: user === "a" ? "研究员 A" : "研究员 B",
          role: "researcher",
          view: v,
        };
      }
      if (p.path === "/auth/login" && p.method === "POST") {
        fields(p.data, "code internal_consent");
        const code = p.data.code;
        assert(
          typeof code === "string" &&
            code.length <= 160 &&
            p.data.internal_consent === true,
        );
        const user = same(code, config.WORK_A)
          ? "a"
          : same(code, config.WORK_B)
            ? "b"
            : "";
        const next = token(),
          ip = h["x-envoy-external-address"];
        const r = await rpc({
          op: "login",
          user,
          sid: hash(next),
          old: sid,
          source: hash(isIP(ip || "") ? ip : "shared"),
        });
        assert(user && r.user === user, "login");
        res.setHeader("Set-Cookie", cookie(next, 28800));
        return res.end(JSON.stringify(profile(user, hash("view:" + next))));
      }
      assert(raw, "session");
      if (p.path === "/auth/me" && p.method === "GET")
        return res.end(
          JSON.stringify(profile((await rpc({ op: "me", sid })).user, view)),
        );
      assert(p.view === view, "session");
      if (p.path === "/auth/logout" && p.method === "POST") {
        const data = await rpc({ op: "logout", sid });
        res.setHeader("Set-Cookie", cookie("", 0));
        return res.end(JSON.stringify(data));
      }
      const out = await apply(rpc, sid, p);
      res.statusCode = out.status;
      res.end(JSON.stringify(out.data));
    } catch (e) {
      const code = Object.hasOwn(errors, e.message) ? e.message : "unavailable";
      const [n, message] = errors[code];
      res.statusCode = n;
      res.end(JSON.stringify({ error: { code, message } }));
    }
  });
}
module.exports = { server, worker, hash };
if (require.main === module) server(process.env).listen(9000, "0.0.0.0");
