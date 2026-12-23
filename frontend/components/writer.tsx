"use client";
import { Assistant, CopyButton, chapterText } from "./assistant";
import { useReferences } from "./library";
import { useEffect, useRef, useState } from "react";
import {
  Check,
  CheckCircle2,
  ChevronRight,
  Circle,
  Clock3,
  History,
  Menu,
  PencilLine,
  RefreshCw,
  TriangleAlert,
} from "lucide-react";
import { api, ApiError, Detail, message, Report } from "@/lib/api";
import {
  Progress,
  ProgressData,
  Version,
  Generation,
  cn,
  stateNames,
  sendGeneration,
} from "@/lib/writing";
import { WritingConfirm } from "./writing-confirm";
import { Back, Modal, Notice } from "./common";
import { z } from "zod";

type Edit = { version: number; paragraphs: string[]; key: string };
const failures: Record<string, string> = {
  NO_MATCH: "没有检索到与本章相关的片段。",
  LOCAL_MODEL: "暂时无法生成本章，请稍后重试。",
  NOT_STARTED: "本章尚未生成，可继续撰写。",
  TIMEOUT: "本章生成超时，请稍后重试。",
  INTERRUPTED: "本章生成中断，请稍后重试。",
  UNSETTLED: "上一笔用量待核对，已暂停付费生成。",
  BUDGET: "本次生成超出预算。",
  FORMAT: "正文结构不完整。",
  QUALITY: "正文与小节数量不符或段落重复。",
  REFERENCE: "出现未核实的引用。",
  UNGROUNDED: "出现未提供的数字。",
  NETWORK: "暂时无法生成本章，请稍后重试。",
  DEMO_FAILURE: "示例章节未生成，请重试。",
};
const working = (p: ProgressData) =>
  p.chapters.some((c) => c.state === "running" || c.state === "queued");
export default function Writer({ id }: { id: string }) {
  const root = "/reports/" + id,
    path = root + "/chapters";
  const [report, setReport] = useState<Report>(),
    [data, setData] = useState<ProgressData>();
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [notice, setNotice] = useState("");
  const [index, setIndex] = useState(0),
    [drawer, setDrawer] = useState(false);
  const [edit, setEdit] = useState<Edit>(),
    [generation, setGeneration] = useState<Generation>();
  const [versions, setVersions] = useState<z.infer<typeof Version>[]>();
  const lock = useRef(false),
    epoch = useRef(0);
  useEffect(() => {
    let active = true,
      timer: ReturnType<typeof setTimeout>,
      failures = 0;
    async function read() {
      clearTimeout(timer);
      if (!active || document.hidden || lock.current) return;
      const seq = ++epoch.current;
      try {
        const [r, p] = await Promise.all([
          api(root, Detail),
          api(path, Progress),
        ]);
        if (!active || seq !== epoch.current) return;
        if (
          p.confirmed &&
          (!r.result ||
            p.chapters.some(
              (c, i) =>
                c.version > 0 &&
                c.paragraphs.length !== r.result?.chapters[i].items.length,
            ))
        )
          throw new ApiError("正文与大纲版本不一致，请刷新后核对。", 409);
        setReport(r);
        setData(p);
        if (failures) setError("");
        failures = 0;
        if (working(p)) timer = setTimeout(read, 2000);
      } catch (e) {
        if (!active || seq !== epoch.current) return;
        setError(message(e));
        if (
          !(e instanceof ApiError && e.status >= 400 && e.status < 500) &&
          ++failures <= 3
        )
          timer = setTimeout(read, 2000 * failures);
      }
    }
    const refresh = () => void read();
    document.addEventListener("visibilitychange", refresh);
    void read();
    return () => {
      active = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [root, path, busy]);
  useEffect(() => {
    if (!edit) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [edit]);
  async function run(fn: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    epoch.current++;
    setBusy(true);
    setNotice("");
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(message(e));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  const c = data?.chapters[index],
    outline = report?.result;
  const refs = useReferences(
    id,
    !!report?.source_ids?.length,
    data?.chapters.map((x) => x.version).join(","),
  );
  if (!report || !data || !c || !outline)
    return (
      <main className="writer">
        <Back />
        <Notice text={error} />
        {error ? (
          <button className="secondary" onClick={() => location.reload()}>
            重新读取
          </button>
        ) : data && !data.confirmed ? (
          <Back href={"/reports?report=" + id}>请先核对并确认大纲</Back>
        ) : (
          <p>正在读取正文…</p>
        )}
      </main>
    );
  const active = working(data);
  const running = data.chapters.find((x) => x.state === "running");
  const pending = data.chapters.filter((x) => x.error === "NOT_STARTED").length;
  const section = outline.chapters[index];
  const done = data.completed === 9;
  const dirty =
    edit && edit.paragraphs.some((v, i) => v.trim() !== c.paragraphs[i]);
  const valid =
    edit &&
    edit.paragraphs.every(
      (v) => v.trim() && Array.from(v.trim()).length <= 3000,
    );
  function go(i: number) {
    if (busy || (dirty && !confirm("放弃未保存的正文修改？"))) return;
    setEdit(undefined);
    setDrawer(false);
    setNotice("");
    setError("");
    setIndex(i);
    window.scrollTo(0, 0);
  }
  const nav = (
    <nav aria-label="章节列表">
      {data.chapters.map((ch, i) => {
        const Icon =
          ch.state === "failed"
            ? TriangleAlert
            : ch.accepted
              ? CheckCircle2
              : ch.state === "running"
                ? RefreshCw
                : ch.state === "queued"
                  ? Clock3
                  : Circle;
        return (
          <button
            disabled={busy}
            key={ch.n}
            aria-current={index === i ? "location" : undefined}
            onClick={() => go(i)}
            className={ch.state}
          >
            <span>{String(ch.n).padStart(2, "0")}</span>
            <strong>{ch.title}</strong>
            <Icon
              size={16}
              aria-label={ch.accepted ? "已采纳" : stateNames[ch.state]}
            />
          </button>
        );
      })}
    </nav>
  );
  function accept(next: boolean) {
    if (!c) return;
    void run(async () => {
      const p = await api(path + "/" + c.n + "/accept", Progress, {
        version: c.version,
        action: next ? "next" : "confirm",
      });
      setData(p);
      if (next) go(index + 1);
      else setNotice("已采纳当前版本。");
    });
  }
  return (
    <main className="writer">
      {refs.modal}
      <div className="bookTop">
        <Back href={"/reports?report=" + id}>查看已确认大纲</Back>
        {done && !edit && (
          <a className="primary" href={root + "/preview"}>
            预览全文与导出 <ChevronRight size={17} />
          </a>
        )}
      </div>
      <h1>{outline.info.name}</h1>
      <div className="workMeter">
        <div role="status">
          {report.mode === "demo" && <strong>示例报告 · </strong>}
          {running
            ? "正在生成" + cn(running.n) + " · " + running.title
            : active
              ? "正在排队"
              : done
                ? "九章已完成"
                : "有 " + data.failed + " 章待处理"}
        </div>
        <div>
          已生成 {data.completed} / 9　已采纳 {data.adopted} / 9
          {data.rate !== null
            ? "（" + (data.rate * 100).toFixed(1) + "%）"
            : ""}
        </div>
        <progress value={data.completed} max={9} aria-label="生成进度" />
      </div>
      <Notice text={error} />
      {error && (
        <button className="textbtn" onClick={() => location.reload()}>
          重新核对进度
        </button>
      )}
      {notice && (
        <p role="status" className="savedNote">
          {notice}
        </p>
      )}
      {pending > 0 && !active && !edit && (
        <button
          disabled={busy}
          className="secondary"
          onClick={() => setGeneration({ kind: "resume", count: pending })}
        >
          继续生成未开始的 {pending} 章
        </button>
      )}
      <div className="readingDesk">
        <aside className="catalog">
          <div className="report-side-content">
            <h2>报告目录</h2>
            {nav}
          </div>
        </aside>
        <section className="manuscript" aria-label="章节正文">
          <button className="openCatalog" onClick={() => setDrawer(true)}>
            <Menu size={18} />
            章节目录
          </button>
          <div className="chapterTitle">
            <div>
              <small>
                {cn(c.n)}　{c.accepted ? "已采纳" : stateNames[c.state]}
                {c.version > 0 ? " · 版本 " + c.version : ""}
                {c.edited ? " · 人工修订" : ""}
              </small>
              <h2>{section.title}</h2>
            </div>
            {c.version > 0 && !edit && (
              <button
                className="secondary"
                disabled={busy || c.state === "queued" || c.state === "running"}
                onClick={() => {
                  setNotice("");
                  setEdit({
                    version: c.version,
                    paragraphs: [...c.paragraphs],
                    key: crypto.randomUUID(),
                  });
                }}
              >
                <PencilLine size={16} />
                编辑正文
              </button>
            )}
          </div>
          {c.error && (
            <div className="writeWarning">
              {!report.internal_text &&
              !report.source_ids?.length &&
              report.mode === "real" &&
              ["TIMEOUT", "INTERRUPTED"].includes(c.error)
                ? "本章生成中断，请核对用量后重试。"
                : failures[c.error] || "本章未能生成，请核对后重试。"}
              {c.version > 0 && " 下方保留最近的有效版本。"}
            </div>
          )}
          {edit && (
            <div className="editRibbon">
              <span>
                {report.source_ids?.length
                  ? "改动过的段落将解除旧引用。"
                  : edit.version !== c.version
                    ? "版本已更新，请保留输入并核对。"
                    : "保存后可在历史版本中查看原稿。"}
              </span>
              <button
                disabled={busy}
                className="textbtn"
                onClick={() => {
                  if (!dirty || confirm("放弃本次修改？")) setEdit(undefined);
                }}
              >
                取消
              </button>
              <button
                className="primary"
                disabled={
                  busy || !valid || !dirty || edit.version !== c.version
                }
                onClick={() =>
                  run(async () => {
                    const p = await api(
                      path + "/" + c.n,
                      Progress,
                      {
                        version: edit.version,
                        paragraphs: edit.paragraphs.map((v) => v.trim()),
                      },
                      edit.key,
                    );
                    setData(p);
                    setEdit(undefined);
                    setNotice(
                      "修改已保存 · 版本 " +
                        p.chapters[index].version +
                        "，请核对后采纳。",
                    );
                  })
                }
              >
                保存修改
              </button>
            </div>
          )}
          {!edit && !busy && !active && report.mode !== "aihubmix" && (
            <div className="editorStrip">
              {c.version > 0 && (
                <CopyButton
                  key={c.n + "-" + c.version}
                  id={id}
                  n={c.n}
                  text={chapterText({
                    ...c,
                    items: section.items,
                    references: refs.sources(c.n, c.version),
                  })}
                />
              )}
              <Assistant
                id={id}
                linked={!!report.source_ids?.length}
                versions={
                  done ? data.chapters.map((ch) => ch.version) : undefined
                }
                onApply={() => {
                  setNotice("已保存新版本，请重新核对改动章节。");
                  void api(path, Progress)
                    .then(setData)
                    .catch(() => location.reload());
                }}
              />
              <small>选中同一小节内的文字即可润色、扩写或缩写。</small>
            </div>
          )}
          {section.items.map((title, j) => (
            <div className="passage" key={j}>
              <h3>
                {c.n}.{j + 1}　{title}
              </h3>
              {edit ? (
                <>
                  <textarea
                    rows={5}
                    maxLength={3000}
                    aria-label={title + "正文"}
                    disabled={busy}
                    value={edit.paragraphs[j]}
                    onChange={(e) => {
                      const paragraphs = [...edit.paragraphs];
                      paragraphs[j] = e.target.value;
                      setEdit({
                        ...edit,
                        paragraphs,
                        key: crypto.randomUUID(),
                      });
                    }}
                  />
                  {!edit.paragraphs[j].trim() && <small>请填写本节正文</small>}
                </>
              ) : (
                <>
                  <p
                    data-n={c.n}
                    data-section={j + 1}
                    data-version={c.state === "done" ? c.version : undefined}
                  >
                    {c.paragraphs[j] ||
                      (c.error ? "等待补写" : "整章完成后显示正文。")}
                  </p>
                  {refs.link(c.n, c.version, j + 1)}
                </>
              )}
            </div>
          ))}
          {!edit && (
            <div className="reviewTools">
              {c.version > 0 && (
                <button
                  disabled={busy}
                  className="textbtn"
                  onClick={() =>
                    run(async () =>
                      setVersions(
                        await api(
                          path + "/" + c.n + "/versions",
                          Version.array(),
                        ),
                      ),
                    )
                  }
                >
                  <History size={16} />
                  历史版本
                </button>
              )}
              {!active && c.error !== "NOT_STARTED" && (
                <button
                  className="textbtn"
                  disabled={busy}
                  onClick={() => setGeneration({ kind: "retry", chapter: c })}
                >
                  <RefreshCw size={15} />
                  {c.version ? "重写本章" : "重试本章"}
                </button>
              )}
              {c.version > 0 &&
                !c.accepted &&
                (c.state === "done" || c.state === "failed") && (
                  <button
                    disabled={busy}
                    className="secondary"
                    onClick={() => accept(false)}
                  >
                    <Check size={16} />
                    确认采纳
                  </button>
                )}
              {index < 8 &&
                (c.version > 0 &&
                !c.edited &&
                !c.accepted &&
                c.state === "done" ? (
                  <button
                    disabled={busy}
                    className="primary"
                    onClick={() => accept(true)}
                  >
                    采纳并看下一章
                  </button>
                ) : (
                  <button
                    disabled={busy}
                    className="secondary"
                    onClick={() => go(index + 1)}
                  >
                    下一章
                  </button>
                ))}
            </div>
          )}
        </section>
      </div>
      {drawer && (
        <Modal title="报告目录" onClose={() => setDrawer(false)}>
          <div className="catalog mobileCatalog">{nav}</div>
        </Modal>
      )}
      {versions && (
        <Modal
          title={cn(c.n) + " · 历史版本"}
          onClose={() => setVersions(undefined)}
        >
          {versions.map((v) => (
            <details className="revision" key={v.version}>
              <summary>
                版本 {v.version} · {v.edited ? "人工修订" : "生成稿"} ·{" "}
                {v.created} {v.version === c.version ? "当前" : ""}
              </summary>
              {v.paragraphs.map((p, j) => (
                <div key={j}>
                  <h3>{section.items[j]}</h3>
                  <p>{p}</p>
                </div>
              ))}
            </details>
          ))}
        </Modal>
      )}
      {generation && (
        <WritingConfirm
          report={report}
          action={generation}
          busy={busy}
          cancel={() => setGeneration(undefined)}
          submit={() =>
            run(async () => {
              try {
                setData(await sendGeneration(report, generation));
              } finally {
                setGeneration(undefined);
              }
            })
          }
        />
      )}
    </main>
  );
}
