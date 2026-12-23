// All state transitions use a session scoped read and compare-and-swap.
const { randomBytes } = require("node:crypto");
const id = () => randomBytes(16).toString("hex");
const stamp = () =>
  new Date(Date.now() + 28800000).toISOString().slice(0, 19).replace("T", " ");
const assert = (ok, code = "invalid") => {
  if (!ok) throw Error(code);
};
const fields = (p, keys) =>
  assert(
    p &&
      typeof p === "object" &&
      !Array.isArray(p) &&
      Object.keys(p).every((k) => keys.split(" ").includes(k)),
  );
const text = (x, n = 160) =>
  typeof x === "string" &&
  x.trim() &&
  x.length <= n &&
  !/[\x00-\x08\x0b-\x1f]/.test(x);
const match = (v, w) => JSON.stringify(v) === JSON.stringify(w);
const validKey = (k) => typeof k === "string" && /^[0-9a-f-]{32,36}$/.test(k);
const detail = (d) => ({
  ...d.summary,
  revision: d.revision,
  result: d.result,
  error: d.error,
  internal_text: true,
  local_outline: true,
});
function progress(d) {
  const chapters = d.chapters.map(({ history, ...c }) => c);
  const count = (fn) => chapters.filter(fn).length;
  const completed = count((c) => c.state === "done"),
    failed = count((c) => c.state === "failed"),
    adopted = count((c) => c.accepted);
  return {
    confirmed: d.confirmed,
    chapters,
    completed,
    failed,
    adopted,
    rate: d.confirmed ? adopted / 9 : null,
    state: !d.confirmed
      ? "unconfirmed"
      : completed === 9
        ? "complete"
        : "generating",
  };
}
function book(d) {
  assert(progress(d).completed === 9, "stale");
  const chapters = d.chapters.map((c) => ({
    n: c.n,
    title: c.title,
    version: c.version,
    paragraphs: c.paragraphs,
    items: d.result.chapters[c.n - 1].items,
  }));
  return {
    info: d.result.info,
    report_title: d.summary.name,
    label: "待审核初稿",
    chapters,
    characters: chapters.flatMap((c) => c.paragraphs).join("").length,
  };
}
function outline(chapters, model = false) {
  assert(Array.isArray(chapters) && chapters.length === 9);
  for (const c of chapters) {
    fields(c, "title items");
    assert(
      text(c.title) &&
        !/[\r\n]/.test(c.title) &&
        Array.isArray(c.items) &&
        c.items.length >= (model ? 3 : 1) &&
        c.items.length <= (model ? 5 : 20) &&
        new Set(c.items).size === c.items.length &&
        c.items.every((x) => text(x) && !/[\r\n]/.test(x)),
    );
  }
}
function version(c, paragraphs, edited) {
  assert(Array.isArray(paragraphs) && paragraphs.every((v) => text(v, 3000)));
  c.paragraphs = paragraphs;
  c.edited = edited;
  c.version++;
  c.accepted = false;
  c.state = "done";
  c.error = null;
  c.history.unshift({
    created: stamp(),
    paragraphs,
    version: c.version,
    edited,
  });
}
function status(d) {
  if (d.confirmed) {
    const p = progress(d);
    d.summary.writing =
      p.completed === 9
        ? "正文完成"
        : p.failed
          ? "有章节待重试"
          : "已完成 " + p.completed + "/9 章";
  }
}
async function apply(rpc, sid, req) {
  const { method, path, key } = req,
    p = req.data;
  const get = method === "GET",
    post = method === "POST",
    put = method === "PUT";
  assert(
    typeof path === "string" &&
      path.length < 138 &&
      (get ? p === null : post || put),
  );
  const db = (op, fields = {}) => rpc({ op, sid, ...fields });
  const ok = (data) => ({ data, status: 200 });
  if (get && ["/samples", "/config"].includes(path)) {
    await db("me");
    return ok(
      path === "/samples"
        ? []
        : {
            internal_text: true,
            real_available: true,
            aihubmix_available: false,
          },
    );
  }
  if (path === "/draft") {
    if (get)
      return ok(
        (await db("draft")).draft || {
          description: "",
          sample: null,
          request_id: id(),
        },
      );
    fields(
      p,
      "description request_id sample source_ids previous_description previous_sources",
    );
    assert(
      put &&
        typeof p.description === "string" &&
        p.description.length <= 2000 &&
        validKey(p.request_id) &&
        !p.sample &&
        !p.source_ids?.length &&
        !p.previous_sources?.length,
    );
    const draft = {
      description: p.description,
      request_id: p.request_id,
      sample: null,
    };
    return ok(
      (await db("scratch", { draft, previous: p.previous_description })).draft,
    );
  }
  if (get && /^\/reports(\?limit=50&offset=0)?$/.test(path))
    return ok((await db("list")).items);
  if (post && path === "/reports") {
    fields(p, "description mode");
    assert(validKey(key) && p.mode === "real" && text(p.description, 2000));
    const summary = {
      id: id(),
      name:
        p.description
          .replace(/^项目名称[：:]\s*/, "")
          .split(/[，。；\n]/)[0]
          .slice(0, 40) || "未命名报告",
      description: p.description,
      created: stamp(),
      status: "draft",
      mode: "real",
      outline_locked: false,
    };
    const data = {
      summary,
      revision: 0,
      result: null,
      error: null,
      chapters: [],
      confirmed: null,
      files: [],
      tasks: [],
      outlines: [],
    };
    return ok(detail((await db("new", { key, id: summary.id, data })).data));
  }
  const m = path.match(/^\/reports\/([a-f0-9]{32})(\/.*)?$/);
  assert(m);
  const rid = m[1],
    suffix = m[2] || "";
  const download = suffix.match(/^\/exports\/([a-f0-9]{32})$/);
  if (get && download)
    return ok(await db("download", { id: rid, fid: download[1] }));
  const { data: d, seq } = await db("read", { id: rid });
  const s = d.summary;
  const save = async (result, cost = 0, code = 200) => {
    status(d);
    assert(Buffer.byteLength(JSON.stringify(d)) < 1200000, "limit");
    await db("save", { data: d, id: rid, seq, cost });
    return { status: code, data: result };
  };
  const versions = () => d.chapters.map((c) => c.version);
  const chapter = suffix.match(
    /^\/chapters\/([1-9])(?:\/(accept|versions|retry))?$/,
  );
  const c = chapter && d.chapters[Number(chapter[1]) - 1];
  if (get) {
    if (!suffix) return ok(detail(d));
    if (suffix === "/chapters") return ok(progress(d));
    if (c && chapter[2] === "versions") return ok(c.history);
    if (suffix === "/fulltext") return ok(book(d));
    if (suffix === "/exports") return ok(d.files);
    const check = suffix.match(/^\/exports\/check\/([a-f0-9]{32})$/);
    if (check) {
      if (d.job?.ticket === check[1])
        return { status: 202, data: { ticket: check[1] } };
      const file = d.files.find((f) => f.id === check[1]);
      assert(file, "export");
      return ok(file);
    }
    if (suffix === "/assistant") return ok(d.tasks);
    throw Error("invalid");
  }
  if (post && suffix === "/remove") {
    fields(p, "confirmed revision");
    assert(p.confirmed === true && p.revision === seq, "stale");
    return ok(await db("remove", { id: rid, seq }));
  }
  if (post && suffix === "/copy") {
    fields(p, "n");
    return ok({ ok: true });
  }
  if (put && suffix === "/requirements") {
    fields(p, "description previous_description");
    assert(
      s.status === "draft" &&
        s.description === p.previous_description &&
        text(p.description, 2000),
      "stale",
    );
    s.description = p.description;
    s.name = p.description.slice(0, 40);
    return save(detail(d));
  }
  if (post && suffix === "/generate") {
    fields(p, "consent expected_description allow_cross_border");
    assert(["draft", "failed"].includes(s.status) && !d.job, "stale");
    assert(
      p.consent === true &&
        p.expected_description === s.description &&
        !p.allow_cross_border,
    );
    s.status = "running";
    d.error = null;
    d.job = { kind: "outline" };
    return save(detail(d), 1);
  }
  assert(s.status === "ready", "stale");
  if (post && suffix === "/outline") {
    fields(p, "revision chapters");
    assert(!d.confirmed && p.revision === d.revision, "stale");
    outline(p.chapters);
    d.outlines.push(d.result.chapters);
    d.result.chapters = p.chapters;
    d.revision++;
    return save(detail(d));
  }
  if (post && suffix === "/chapters/confirm") {
    fields(p, "confirmed consent expected_count revision");
    assert(!d.confirmed && p.revision === d.revision, "stale");
    assert(
      p.confirmed === true && p.consent === true && p.expected_count === 9,
    );
    s.outline_locked = true;
    d.confirmed = stamp();
    d.chapters = d.result.chapters.map((ch, i) => ({
      n: i + 1,
      title: ch.title,
      state: "queued",
      version: 0,
      attempt: 1,
      accepted: false,
      edited: false,
      error: null,
      paragraphs: [],
      history: [],
    }));
    d.job = { kind: "chapter", n: 1 };
    d.chapters[0].state = "running";
    return save(progress(d), 9);
  }
  assert(d.confirmed, "stale");
  if (c && put && !chapter[2]) {
    fields(p, "version paragraphs");
    assert(p.version === c.version && c.state === "done", "stale");
    assert(p.paragraphs?.length === d.result.chapters[c.n - 1].items.length);
    version(c, p.paragraphs, true);
    return save(progress(d));
  }
  if (c && post && chapter[2] === "accept") {
    fields(p, "version action");
    assert(
      c.state === "done" &&
        c.version === p.version &&
        ["next", "confirm"].includes(p.action),
      "stale",
    );
    c.accepted = true;
    return save(progress(d));
  }
  assert(!d.job, "busy");
  if (c && post && chapter[2] === "retry") {
    fields(p, "consent revision expected_count attempt version rewrite");
    assert(
      ["done", "failed"].includes(c.state) &&
        c.version === p.version &&
        c.attempt === p.attempt &&
        p.revision === d.revision,
      "stale",
    );
    assert(
      p.consent === true &&
        p.expected_count === 1 &&
        (!c.version || p.rewrite === true),
    );
    c.state = "running";
    c.attempt++;
    d.job = { kind: "chapter", n: c.n };
    return save(progress(d), 1);
  }
  if (post && suffix === "/chapters/resume") {
    fields(p, "consent revision expected_count");
    const failed = d.chapters.filter((c) => c.state === "failed");
    assert(
      p.consent === true &&
        p.revision === d.revision &&
        failed.length &&
        failed.length === p.expected_count,
      "stale",
    );
    for (const ch of failed) {
      ch.attempt++;
      ch.state = "queued";
    }
    d.job = { kind: "chapter", n: failed[0].n };
    failed[0].state = "running";
    return save(progress(d), failed.length);
  }
  if (post && suffix === "/exports") {
    fields(p, "confirmed versions");
    assert(p.confirmed === true && match(versions(), p.versions), "stale");
    book(d);
    assert(d.files.length < 20, "limit");
    const ticket = id();
    d.job = { kind: "export", ticket, versions: p.versions };
    return save({ ticket }, 0, 202);
  }
  if (post && suffix === "/assistant") {
    fields(p, "action selected versions n section offset confirmed");
    assert(["polish", "shorten", "expand", "optimize"].includes(p.action));
    if (p.action === "optimize")
      assert(
        p.confirmed === true &&
          progress(d).completed === 9 &&
          match(p.versions, versions()),
        "stale",
      );
    else {
      assert(Number.isInteger(p.n) && Number.isInteger(p.section));
      const ch = d.chapters[p.n - 1];
      assert(
        ch?.state === "done" &&
          match(p.versions, [ch.version]) &&
          text(p.selected, 3000) &&
          Number.isInteger(p.offset) &&
          p.offset >= 0 &&
          Array.from(ch.paragraphs[p.section - 1] || "")
            .slice(p.offset)
            .join("")
            .startsWith(p.selected),
        "stale",
      );
    }
    const task = {
      id: id(),
      action: p.action,
      state: "running",
      question: "",
      output: null,
      error: null,
      versions: versions(),
    };
    d.tasks.unshift(task);
    d.job = { kind: "assistant", input: p };
    return save(task, 1);
  }
  const decision = suffix.match(/^\/assistant\/([a-f0-9]{32})\/decision$/);
  if (post && decision) {
    fields(p, "decision");
    const t = d.tasks.find((t) => t.id === decision[1]);
    assert(t?.state === "ready", "stale");
    if (p.decision === "apply") {
      assert(match(t.versions, versions()), "stale");
      const edits = new Map();
      for (const change of t.output.changes) {
        const ch = d.chapters[change.n - 1],
          i = change.section - 1;
        assert(
          ch?.state === "done" && ch.paragraphs[i] === change.before,
          "stale",
        );
        const paragraphs = edits.get(ch) || [...ch.paragraphs];
        paragraphs[i] = change.after;
        edits.set(ch, paragraphs);
      }
      for (const [ch, paragraphs] of edits) version(ch, paragraphs, true);
      t.state = "applied";
    } else {
      assert(p.decision === "discard");
      t.state = "discarded";
    }
    return save(t);
  }
  throw Error("invalid");
}
module.exports = {
  apply,
  assert,
  fields,
  progress,
  book,
  status,
  version,
  outline,
  stamp,
  text,
};
