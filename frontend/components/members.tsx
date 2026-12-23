"use client";
import { useContext, useState, useEffect, useRef } from "react";
import { z } from "zod";
import { RefreshCw, ShieldCheck } from "lucide-react";
import { api, message, ApiError } from "@/lib/api";
import { Role, RoleContext, roleText, roleHelp, RoleName } from "@/lib/roles";
import { Modal, Notice, Back } from "./common";

const Member = z.object({
  id: z.string(),
  name: z.string(),
  role: Role,
  revision: z.number().int(),
});
type Person = z.infer<typeof Member>;
export function Members() {
  const role = useContext(RoleContext);
  const [list, setList] = useState<Person[]>(),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [person, setPerson] = useState<Person>(),
    [next, setNext] = useState<RoleName>("researcher");
  const [refresh, setRefresh] = useState(0),
    [busy, setBusy] = useState(false);
  const lock = useRef(false);
  useEffect(() => {
    if (role !== "super") return;
    let active = true;
    api("/members", Member.array())
      .then((rows) => {
        if (active) {
          setList(rows);
          setError("");
        }
      })
      .catch((e) => {
        if (active) {
          setList(undefined);
          setError(message(e));
        }
      });
    return () => {
      active = false;
    };
  }, [role, refresh]);
  if (role !== "super")
    return (
      <main className="kb wrap">
        <Back />
        <Notice text="仅超级管理员可查看团队成员。" />
      </main>
    );
  async function change() {
    if (!person || lock.current || person.role === next) return;
    lock.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const row = await api("/members/" + person.id + "/role", Member, {
        role: next,
        revision: person.revision,
        confirmed: true,
      });
      setList((old) => old?.map((p) => (p.id === row.id ? row : p)));
      setNotice(
        row.name + " 已调整为" + roleText[row.role] + "，请该成员重新登录。",
      );
      setPerson(undefined);
      setRefresh((x) => x + 1);
    } catch (e) {
      setError(message(e));
      if (e instanceof ApiError && [401, 403].includes(e.status))
        setList(undefined);
      setPerson(undefined);
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  return (
    <main className="kb wrap teamPage">
      <header>
        <div>
          <h1>团队管理</h1>
          <p>分配成员角色。所有角色都只能查看自己的报告和资料。</p>
        </div>
        <button
          className="icon"
          aria-label="刷新成员"
          onClick={() => {
            setNotice("");
            setRefresh((x) => x + 1);
          }}
        >
          <RefreshCw size={17} />
        </button>
      </header>
      <div className="kbTitle">
        <h2>团队成员 {list && <small>{list.length}</small>}</h2>
      </div>
      <Notice text={error} />
      {notice && (
        <p role="status" className="savedNote">
          {notice}
        </p>
      )}
      {!list && !error && <p role="status">正在读取成员…</p>}
      {list?.length === 0 && <p>没有可调整的成员。</p>}
      <section className="teamRows">
        {list?.map((p) => (
          <article key={p.id}>
            <span className="avatar">{p.name[0]}</span>
            <div>
              <h3>{p.name}</h3>
              <small>{roleHelp[p.role]}</small>
            </div>
            <span className={"memberRole " + p.role}>{roleText[p.role]}</span>
            <button
              className="textbtn"
              onClick={() => {
                setPerson(p);
                setNext(p.role);
                setError("");
                setNotice("");
              }}
            >
              调整角色
            </button>
          </article>
        ))}
      </section>
      <p className="teamFoot">
        <ShieldCheck size={17} />
        角色变更后原登录失效，成员的报告和资料归属不变。
      </p>
      {person && (
        <Modal
          title="调整角色"
          onClose={() => {
            if (!lock.current) setPerson(undefined);
          }}
        >
          <p className="description">
            {person.name} 当前为{roleText[person.role]}。请选择新的角色。
          </p>
          <fieldset className="roleOptions">
            <legend className="sr-only">新角色</legend>
            {Role.options.map((k) => (
              <label key={k}>
                <input
                  type="radio"
                  name="role"
                  checked={next === k}
                  value={k}
                  disabled={busy}
                  onChange={() => setNext(k)}
                />
                <span>
                  <strong>{roleText[k]}</strong>
                  <small>{roleHelp[k]}</small>
                </span>
              </label>
            ))}
          </fieldset>
          <p className="description" role="status">
            {next === person.role
              ? "团队至少保留一名超级管理员。"
              : person.name +
                " 将从" +
                roleText[person.role] +
                "调整为" +
                roleText[next] +
                "。确认后需要重新登录。"}{" "}
          </p>
          <div className="actions">
            <button
              disabled={busy}
              className="secondary"
              onClick={() => setPerson(undefined)}
            >
              取消
            </button>
            <button
              disabled={busy || next === person.role}
              className="primary"
              onClick={change}
            >
              {busy ? "提交中…" : "确认调整"}
            </button>
          </div>
        </Modal>
      )}
    </main>
  );
}
