const { test } = require("node:test"),
  assert = require("node:assert/strict"),
  fs = require("node:fs");
const { PGlite } = require("@electric-sql/pglite");
require("node:fs").mkdirSync("../../data/cloud-workspace", {recursive:true, mode:0o700});
const { apply } = require("./operations");
const { worker } = require("./index");
async function setup(db) {
  await db.exec(
    "CREATE ROLE service_role BYPASSRLS;CREATE ROLE anon;CREATE ROLE authenticated;",
  );
  await db.exec(
    fs
      .readFileSync(__dirname + "/schema.sql", "utf8")
      .replace("__STOP__", String(Math.floor(Date.now() / 1000) + 86400)),
  );
}
const call = (db) => async (p) => {
  const r = (
    await db.query("SELECT public.h2yan_work($1::jsonb) r", [JSON.stringify(p)])
  ).rows[0].r;
  if (r.error) throw Error(r.error);
  return r;
};
module.exports = { setup, call };
if (require.main === module)
  test("受邀工作台 · PostgreSQL 隔离演练", async (t) => {
    const tmp = fs.mkdtempSync("../../data/cloud-workspace/temp-");
    let db = new PGlite(tmp + "/db");
    try {
      await setup(db);
      await t.test("客户端不得读取或写入", async () => {
        for (const role of ["anon", "authenticated"]) {
          await db.exec("SET ROLE " + role);
          await assert.rejects(
            db.query("SELECT * FROM public.h2yan_work_reports"),
            { code: "42501" },
          );
          await assert.rejects(db.query("SELECT public.h2yan_work('{}')"), {
            code: "42501",
          });
        }
      });
      await db.exec("SET ROLE service_role");
      let rpc = call(db);
      const api = async (
        path,
        data,
        method = data ? "POST" : "GET",
        sid = "a",
      ) =>
        (await apply(rpc, sid, { method, path, data: data || null, key })).data;
      const key = crypto.randomUUID(),
        description = "虚构项目测试";
      const login = (user, source) =>
        rpc({ op: "login", user, sid: user, source });
      await t.test("连续五次错误锁定，另一个来源可登录", async () => {
        for (let i = 0; i < 5; i++)
          await assert.rejects(login("", "test"), /login/);
        await assert.rejects(login("a", "test"), /limited/);
        await login("a", "aIP");
        await login("b", "bIP");
        await assert.rejects(api("/reports", null, "GET", "other"), /session/);
      });
      const draft = {
        description,
        request_id: key,
        previous_description: "",
        sample: null,
      };
      await api("/draft", draft, "PUT");
      await assert.rejects(api("/draft", draft, "PUT"), /stale/);
      const create = () => api("/reports", { description, mode: "real" });
      const [a, b] = await Promise.all([create(), create()]);
      const base = "/reports/" + a.id,
        read = () => rpc({ op: "read", id: a.id, sid: "a" });
      await t.test("防止草稿覆盖、重复提交、越权和附件", async () => {
        assert.equal(a.id, b.id);
        await assert.rejects(api(base, null, "GET", "b"), /denied/);
        assert.deepEqual(await api("/reports", null, "GET", "b"), []);
        await assert.rejects(
          api(base + "/generate", {
            consent: true,
            expected_description: description,
            attachments: [],
          }),
          /invalid/,
        );
        await assert.rejects(
          api(base + "/generate", {
            consent: false,
            expected_description: description,
          }),
          /invalid/,
        );
      });
      const claim = () => worker(rpc, { op: "claim" });
      const finish = (j, value) =>
        worker(rpc, { op: "finish", id: j.id, lease: j.lease, value });
      await api(base + "/generate", {
        consent: true,
        expected_description: description,
      });
      const j = await claim();
      await t.test("领取超时只标记中断，旧回执失效", async () => {
        assert((await claim()).empty);
        await db.exec("UPDATE public.h2yan_work_reports SET deadline=now()");
        const lost = await claim();
        assert(lost.lost);
        await assert.rejects(finish(j, {}), /stale/);
        await worker(rpc, {
          op: "finish",
          id: lost.id,
          lease: lost.lease,
          error: "INTERRUPTED",
        });
        assert.equal((await api(base)).status, "failed");
      });
      await api(base + "/generate", {
        consent: true,
        expected_description: description,
      });
      const chapters = Array.from({ length: 9 }, (_, i) => ({
        title: "测试章节" + i,
        items: ["甲", "乙", "丙"],
      }));
      await finish(await claim(), {
        info: {
          name: "虚构",
          location: "待补充",
          scale: "待补充",
          technology: "待补充",
          client: "待补充",
        },
        chapters,
      });
      await t.test("先确认大纲、保存修订不触发生成、跨版本失败", async () => {
        await api(base + "/outline", { chapters, revision: 0 });
        assert((await claim()).empty);
        const consent = { consent: true, expected_count: 9, confirmed: true };
        await assert.rejects(
          api(base + "/chapters/confirm", { ...consent, revision: 0 }),
          /stale/,
        );
        await api(base + "/chapters/confirm", { ...consent, revision: 1 });
        await assert.rejects(
          api(base + "/outline", { chapters, revision: 1 }),
          /stale/,
        );
      });
      await t.test("重启后按章恢复，旧版本不覆盖新版本", async () => {
        await db.close();
        db = new PGlite(tmp + "/db");
        await db.exec("SET ROLE service_role");
        rpc = call(db);
        for (let i = 1; i <= 9; i++) {
          const c = await claim();
          assert.equal(c.n, i);
          await finish(c, ["正文甲", "正文乙", "正文丙"]);
        }
        const edit = () =>
          api(
            base + "/chapters/1",
            { version: 1, paragraphs: ["修改", "文字", "校验"] },
            "PUT",
          );
        await edit();
        await assert.rejects(edit(), /stale/);
        assert.equal((await api(base + "/chapters/1/versions")).length, 2);
      });
      await t.test("本人下载、他人不可取、删除联动清理", async () => {
        const book = await api(base + "/fulltext");
        const { ticket } = await api(base + "/exports", {
          confirmed: true,
          versions: book.chapters.map((c) => c.version),
        });
        const content = Buffer.concat([
          Buffer.from([80, 75, 3, 4]),
          Buffer.alloc(2000),
          Buffer.from("word/document.xml[Content_Types].xml"),
        ]).toString("base64");
        await finish(await claim(), content);
        const file = base + "/exports/" + ticket;
        assert.equal((await api(file)).content, content);
        await assert.rejects(api(file, null, "GET", "b"), /denied/);
        const revision = (await read()).seq;
        await assert.rejects(
          api(base + "/remove", { revision, confirmed: false }),
          /stale/,
        );
        await api(base + "/remove", { revision, confirmed: true });
        await assert.rejects(api(file), /denied/);
        assert.equal(
          (await db.query("SELECT * FROM public.h2yan_work_files")).rows.length,
          0,
        );
      });
    } finally {
      await db.close();
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  });
