const { PGlite } = require("@electric-sql/pglite");
require("node:fs").mkdirSync("../../data/cloud-workspace", {recursive:true, mode:0o700});
const { setup, call } = require("./test.cjs"),
  { server, hash } = require("./index");
const fs = require("node:fs"),
  crypto = require("node:crypto");
(async () => {
  const db = new PGlite();
  await setup(db);
  await db.exec("SET ROLE service_role");
  const token = () => crypto.randomBytes(20).toString("hex");
  const x = {
    a: token(),
    b: token(),
    worker: token(),
    stop: Math.floor(Date.now() / 1000) + 1800,
  };
  fs.writeFileSync("../../data/cloud-workspace/.local", JSON.stringify(x), {
    mode: 0o600,
  });
  server(
    {
      WORK_A: hash(x.a),
      WORK_B: hash(x.b),
      WORK_MAC: hash(x.worker),
      WORK_STOP: x.stop,
      WORK_ORIGIN: "http://localhost:3094",
    },
    call(db),
    "../../data/cloud-workspace/dist",
  ).listen(3094, "127.0.0.1", () => console.log("local test ready"));
})();
