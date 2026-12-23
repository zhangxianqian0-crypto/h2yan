"use client";
import { RoleContext } from "@/lib/roles";
import { useEffect, useState, useRef, useContext } from "react";
import { z } from "zod";
import {
  UploadCloud,
  Search,
  Paperclip,
  FileText,
  BookOpen,
  ArrowUpRight,
  RefreshCw,
} from "lucide-react";
import { api, message, Report, Detail, uploadFile } from "@/lib/api";
import { Modal, Notice } from "./common";

const Doc = z.object({
  revision: z.number().int().default(1),
  replaces: z.string().nullable().optional(),
  id: z.string(),
  name: z.string(),
  kind: z.string(),
  created: z.string(),
  size: z.number(),
  state: z.enum(["queued", "reading", "indexing", "ready", "failed"]),
  pages: z.number(),
  error: z.string().nullable(),
});
export const Hit = z.object({
  id: z.string(),
  doc: z.string(),
  name: z.string(),
  kind: z.string(),
  page: z.number(),
  passage: z.string(),
  page_text: z.string(),
});
const Citation = Hit.extend({
  n: z.number(),
  version: z.number(),
  section: z.number(),
});
type Entry = z.infer<typeof Doc>;
type Match = z.infer<typeof Hit>;
type Job = { key: string; name: string; percent: number; error?: string };
const states = {
  queued: "排队中",
  reading: "正在解析",
  indexing: "建立索引中",
  ready: "可用",
  failed: "处理失败",
};
const label = (hit: Match) =>
  (hit.kind === "pdf" ? "第" : "预览第") + hit.page + "页";
const find = (text: string) => api("/library/search", Hit.array(), { text });
export function Source({ hit, close }: { hit: Match; close: () => void }) {
  const start = hit.page_text.indexOf(hit.passage);
  return (
    <Modal title="核对原文" onClose={close}>
      <section className="sourcePanel">
        <h3>
          <BookOpen size={19} />
          {hit.name}
        </h3>
        <small>
          {label(hit)} ·{" "}
          {hit.kind === "pdf" ? "PDF 原始页码" : "按每页 1800 字固定分页"}
        </small>
        <div className="sourcePage">
          {start < 0 ? (
            "无法定位原文，请核对资料。"
          ) : (
            <>
              {hit.page_text.slice(0, start)}
              <mark>{hit.passage}</mark>
              {hit.page_text.slice(start + hit.passage.length)}
            </>
          )}
        </div>
      </section>
    </Modal>
  );
}
export function useReferences(id: string, enabled: boolean, versions?: string) {
  const [refs, setRefs] = useState<z.infer<typeof Citation>[]>([]);
  const [err, setErr] = useState("");
  const [chosen, setChosen] = useState<Match>();
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    api("/reports/" + id + "/citations", Citation.array())
      .then((rows) => {
        if (active) {
          setRefs(rows);
          setErr("");
        }
      })
      .catch((e) => {
        if (active) setErr(message(e));
      });
    return () => {
      active = false;
    };
  }, [id, enabled, versions]);
  function link(n: number, v: number, section: number) {
    const r = refs.find(
      (h) => h.n === n && h.version === v && h.section === section,
    );
    if (!r) return null;
    return (
      <button
        type="button"
        className="refLink"
        title={r.name + " · " + label(r)}
        onClick={() => setChosen(r)}
      >
        <BookOpen size={14} />
        <span>{r.name}</span>
        {label(r)}
      </button>
    );
  }
  return {
    link,
    sources(n: number, version: number) {
      return Object.fromEntries(
        refs
          .filter((r) => r.n === n && r.version === version)
          .map((r) => [String(r.section), r.name + " · " + label(r)]),
      );
    },
    modal: (
      <>
        <Notice text={err} />
        {chosen && <Source hit={chosen} close={() => setChosen(undefined)} />}
      </>
    ),
  };
}

export function Picker({
  description,
  ids,
  apply,
  disabled = false,
  minimum = false,
}: {
  description: string;
  ids: string[];
  apply: (ids: string[]) => Promise<void>;
  disabled?: boolean;
  minimum?: boolean;
}) {
  const [draft, setDraft] = useState<string[]>();
  const [docs, setDocs] = useState<Entry[]>([]);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(false);
  async function open() {
    setDraft(ids);
    setQuery("");
    setSuggestions([]);
    setError("");
    setLoading(true);
    try {
      const items = (await api("/library", Doc.array())).filter(
        (d) => d.state === "ready",
      );
      setDocs(items);
      if (description.trim() && items.length) {
        const hits = await find(description.trim());
        setSuggestions([...new Set(hits.map((h) => h.doc))].slice(0, 3));
      }
    } catch (e) {
      setError(message(e));
    } finally {
      setLoading(false);
    }
  }
  const list = docs
    .filter((d) => d.name.toLowerCase().includes(query.trim().toLowerCase()))
    .sort(
      (a, b) =>
        Number(suggestions.includes(b.id)) - Number(suggestions.includes(a.id)),
    );
  return (
    <>
      <button className="chooseRefs" disabled={disabled} onClick={open}>
        <Paperclip size={16} />
        {ids.length
          ? "已选 " + ids.length + " 份资料 · 本机生成"
          : "关联参考资料"}
      </button>
      {draft && (
        <Modal
          title="关联参考资料"
          onClose={() => {
            if (!saving) setDraft(undefined);
          }}
        >
          <div className="refPicker">
            <p>所选资料仅在本机检索与写作，不发往外部平台。</p>
            <input
              type="search"
              placeholder="搜索文件名"
              aria-label="搜索文件名"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <Notice text={error} />
            {loading && <p role="status">正在匹配项目资料…</p>}
            {!loading && !list.length && (
              <p>{query ? "没有匹配的文件" : "还没有可用的资料"}</p>
            )}
            {list.map((doc) => (
              <label key={doc.id}>
                <input
                  type="checkbox"
                  checked={draft.includes(doc.id)}
                  disabled={saving}
                  onChange={(e) =>
                    setDraft(
                      e.target.checked
                        ? [...draft, doc.id]
                        : draft.filter((d) => d !== doc.id),
                    )
                  }
                />
                <span>{doc.name}</span>
                {suggestions.includes(doc.id) && <em>项目推荐</em>}
              </label>
            ))}
            <a href="/library" target="_blank" rel="noreferrer">
              在知识库上传资料 <ArrowUpRight size={16} />
            </a>
            {minimum && <p>本报告使用本机资料，请至少保留一份。</p>}
            <div className="actions">
              <button
                className="secondary"
                disabled={saving}
                onClick={() => setDraft(undefined)}
              >
                取消
              </button>
              <button
                className="primary"
                disabled={saving || !!(minimum && !draft.length)}
                onClick={async () => {
                  setSaving(true);
                  try {
                    await apply([...draft].sort());
                    setDraft(undefined);
                  } catch (e) {
                    setError(message(e));
                  } finally {
                    setSaving(false);
                  }
                }}
              >
                确认选择（{draft.length}）
              </button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}
export async function attach(report: Report, ids: string[]) {
  if (JSON.stringify(report.source_ids ?? []) === JSON.stringify(ids))
    return report;
  return api("/reports/" + report.id + "/sources", Detail, {
    ids,
    previous: report.source_ids ?? [],
  });
}

type Operation = "remove" | "restore" | "replace";
const verbs = { remove: "删除", restore: "恢复", replace: "覆盖" };
function ManageDialog({
  doc,
  action,
  close,
  done,
}: {
  doc: Entry;
  action: Operation;
  close: () => void;
  done: () => void;
}) {
  const [file, setFile] = useState<File>(),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [progress, setProgress] = useState(0);
  const lock = useRef(false);
  async function submit() {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      if (action === "replace") {
        if (
          !file ||
          !file.size ||
          !/[.](pdf|docx?|txt)$/i.test(file.name) ||
          file.size > 50 * 1024 * 1024
        )
          throw Error("请选择不超过 50 MB 的非空 PDF、DOC、DOCX 或 TXT。");
        Doc.parse(await uploadFile(file, setProgress, doc));
      } else
        await api(
          "/library/" + doc.id + "/" + action,
          z.object({ ok: z.literal(true) }),
          { revision: doc.revision, confirmed: true },
        );
      done();
    } catch (e) {
      setError(e instanceof Error ? e.message : message(e));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  return (
    <Modal
      title={verbs[action] + "资料"}
      onClose={() => {
        if (!lock.current) close();
      }}
    >
      <p className="description">
        <strong>{doc.name}</strong>
        <br />
        {action === "restore"
          ? "恢复后会回到我的资料，已完成索引的文件可重新检索。"
          : action === "remove"
            ? "文件移入回收站，新报告将无法选择。已确认报告的旧引用仍可核对。"
            : "新文件索引成功后，原文件才会移入回收站。已确认的报告仍引用原版本。"}
      </p>
      {action === "replace" && (
        <>
          <input
            className="replaceFile"
            aria-label="选择新版本"
            type="file"
            accept=".pdf,.doc,.docx,.txt"
            disabled={busy}
            onChange={(e) => setFile(e.target.files?.[0])}
          />
          {busy && <progress max={100} value={progress} />}
        </>
      )}
      <Notice text={error} />
      <div className="actions">
        <button className="secondary" disabled={busy} onClick={close}>
          取消
        </button>
        <button
          className="primary"
          disabled={busy || (action === "replace" && !file)}
          onClick={submit}
        >
          {busy ? "提交中…" : "确认" + verbs[action]}
        </button>
      </div>
    </Modal>
  );
}

export function Library() {
  const manage = useContext(RoleContext) !== "researcher";
  const [trash, setTrash] = useState(false),
    [pending, setPending] = useState<{ doc: Entry; action: Operation }>(),
    [notice, setNotice] = useState(""),
    [loading, setLoading] = useState(true);
  const [docs, setDocs] = useState<Entry[]>([]),
    [jobs, setJobs] = useState<Job[]>([]);
  const [refresh, setRefresh] = useState(0),
    [drag, setDrag] = useState(false);
  const [error, setError] = useState(""),
    [query, setQuery] = useState(""),
    [busy, setBusy] = useState(false);
  const [results, setResults] = useState<Match[]>(),
    [selected, setSelected] = useState<Match>();
  const input = useRef<HTMLInputElement>(null);
  const chain = useRef(Promise.resolve());
  useEffect(() => {
    let active = true,
      timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const rows = await api(
          trash ? "/library/trash" : "/library",
          Doc.array(),
        );
        if (!active) return;
        setDocs(rows);
        setLoading(false);
        if (rows.some((e) => e.state !== "ready" && e.state !== "failed"))
          timer = setTimeout(load, 1400);
      } catch (e) {
        if (active) {
          setError(message(e));
          setLoading(false);
        }
      }
    }
    void load();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [refresh, trash]);
  function upload(files: FileList | null) {
    for (const file of Array.from(files ?? [])) {
      const key = crypto.randomUUID();
      setJobs((old) => [...old, { key, name: file.name, percent: 0 }]);
      const update = (p: Partial<Job>) =>
        setJobs((rows) =>
          rows.map((r) => (r.key === key ? { ...r, ...p } : r)),
        );
      chain.current = chain.current.then(async () => {
        try {
          if (!/\.(pdf|docx?|txt)$/i.test(file.name) || !file.size)
            throw Error("请上传非空 PDF、DOCX、DOC 或 TXT。");
          if (file.size > 50 * 1024 * 1024) throw Error("文件超过 50 MB。");
          Doc.parse(await uploadFile(file, (percent) => update({ percent })));
          setJobs((rows) => rows.filter((r) => r.key !== key));
          setRefresh((v) => v + 1);
          setResults(undefined);
        } catch (e) {
          update({
            error: e instanceof Error ? e.message : "上传失败，请重新选择。",
          });
        }
      });
    }
  }
  return (
    <main className="kb wrap">
      <header>
        <div>
          <h1>知识库</h1>
          <p>上传项目资料，撰写报告时可直接引用。</p>
        </div>
        <a href="/reports" className="secondary">
          新建报告 <ArrowUpRight size={16} />
        </a>
      </header>
      <input
        type="file"
        hidden
        multiple
        accept=".pdf,.docx,.doc,.txt"
        ref={input}
        onChange={(e) => {
          upload(e.target.files);
          e.target.value = "";
        }}
      />
      {!trash && (
        <button
          type="button"
          className={"dropFiles" + (drag ? " hover" : "")}
          onClick={() => input.current?.click()}
          onDragOver={(e) => {
            e.preventDefault();
            setDrag(true);
          }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            upload(e.dataTransfer.files);
          }}
        >
          <UploadCloud size={28} />
          <span>
            <strong>上传文档</strong> 或拖到这里
          </span>
          <small>PDF、DOCX、DOC、TXT · 单份最多 50 MB · 支持批量选择</small>
        </button>
      )}
      <div aria-live="polite">
        {jobs.map((j) => (
          <div className="uploadJob" key={j.key}>
            {j.name}{" "}
            {j.error ? (
              <>
                <Notice text={j.error} />
                <button
                  className="textbtn"
                  onClick={() =>
                    setJobs((rows) => rows.filter((r) => r.key !== j.key))
                  }
                >
                  移除提示
                </button>
              </>
            ) : (
              <progress value={j.percent} max="100" />
            )}
          </div>
        ))}
      </div>
      <div className="kbTitle">
        <h2>
          {trash ? "回收站" : "我的资料"}{" "}
          <small>{loading ? "" : docs.length}</small>
        </h2>
        {manage && (
          <button
            className="textbtn"
            disabled={busy}
            onClick={() => {
              setDocs([]);
              setLoading(true);
              setResults(undefined);
              setQuery("");
              setNotice("");
              setError("");
              setTrash((v) => !v);
            }}
          >
            {trash ? "返回我的资料" : "回收站"}
          </button>
        )}
        <button
          className="icon"
          aria-label="刷新资料"
          onClick={() => {
            setError("");
            setRefresh((v) => v + 1);
          }}
        >
          <RefreshCw size={16} />
        </button>
      </div>
      {!trash && (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (!query.trim() || busy) return;
            setBusy(true);
            setError("");
            try {
              setResults(await find(query));
            } catch (e) {
              setError(message(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          <Search size={19} />
          <input
            type="search"
            maxLength={2000}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setResults(undefined);
            }}
            placeholder="输入研究问题或关键词，检索原文片段"
            aria-label="检索资料"
          />
          <button disabled={busy || !query.trim()} className="primary">
            {busy ? "检索中…" : "检索"}
          </button>
        </form>
      )}
      {notice && (
        <p role="status" className="savedNote">
          {notice}
        </p>
      )}
      {pending && manage && (
        <ManageDialog
          {...pending}
          close={() => setPending(undefined)}
          done={() => {
            setNotice(
              pending.action === "replace"
                ? "新文件已提交，处理成功后自动切换。"
                : pending.action === "restore"
                  ? "已恢复到我的资料。"
                  : "已移入回收站。",
            );
            setPending(undefined);
            setRefresh((v) => v + 1);
            setResults(undefined);
            setError("");
          }}
        />
      )}
      <Notice text={error} />
      {results ? (
        <>
          <button
            className="textbtn"
            onClick={() => {
              setResults(undefined);
              setQuery("");
            }}
          >
            返回全部资料
          </button>
          {results.length === 0 && <p>没有检索到相关片段，请换个关键词。</p>}
          {results.map((r) => (
            <button key={r.id} className="kbHit" onClick={() => setSelected(r)}>
              <strong>
                {r.name} · {label(r)}
              </strong>
              <p>{r.passage}</p>
            </button>
          ))}
        </>
      ) : (
        <section className="kbRows">
          {loading && (
            <p role="status" className="kbBlank">
              正在读取资料…
            </p>
          )}
          {!loading && !error && !docs.length && (
            <p className="kbBlank">
              {trash
                ? "回收站为空。"
                : "还没有资料。上传后可在新报告中选择引用。"}
            </p>
          )}
          {docs.map((d) => (
            <article key={d.id}>
              <FileText size={22} />
              <div>
                <h3>{d.name}</h3>
                <small>
                  {d.kind.toUpperCase()}　
                  {d.pages
                    ? (d.kind === "pdf" ? "" : "预览 ") + d.pages + " 页　"
                    : ""}
                  {d.created.slice(0, 16)}
                </small>
                {d.error && <Notice text={d.error} />}
              </div>
              <span className={"docState " + d.state}>{states[d.state]}</span>
              {manage && (d.state === "ready" || d.state === "failed") && (
                <section className="docTools">
                  {trash ? (
                    <button
                      className="textbtn"
                      onClick={() => setPending({ doc: d, action: "restore" })}
                    >
                      恢复
                    </button>
                  ) : (
                    <>
                      {d.state === "ready" && (
                        <button
                          className="textbtn"
                          onClick={() =>
                            setPending({ doc: d, action: "replace" })
                          }
                        >
                          覆盖
                        </button>
                      )}
                      <button
                        className="textbtn"
                        onClick={() => setPending({ doc: d, action: "remove" })}
                      >
                        删除
                      </button>
                    </>
                  )}
                </section>
              )}
              {!trash && d.state === "failed" && !d.replaces && (
                <button
                  className="textbtn"
                  onClick={async () => {
                    try {
                      await api("/library/" + d.id + "/retry", Doc, {});
                      setRefresh((v) => v + 1);
                    } catch (e) {
                      setError(message(e));
                    }
                  }}
                >
                  重试
                </button>
              )}
            </article>
          ))}
        </section>
      )}
      {selected && (
        <Source hit={selected} close={() => setSelected(undefined)} />
      )}
    </main>
  );
}
