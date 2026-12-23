"use client";
import { INTERNAL_TEXT } from "@/lib/internal";
import { useEffect, useState, useRef } from "react";
import { BookOpen, Copy, Sparkles, WandSparkles } from "lucide-react";
import { z } from "zod";
import { api, message } from "@/lib/api";
import { cn } from "@/lib/writing";
import { Modal, Notice } from "./common";
import { Hit, Source } from "./library";

const labels = {
  polish: "润色",
  expand: "扩写",
  shorten: "缩写",
  ask: "知识问答",
  optimize: "全文优化",
};
const Job = z.object({
  id: z.string(),
  action: z.enum(["polish", "expand", "shorten", "optimize", "ask"]),
  state: z.enum(["running", "ready", "applied", "discarded", "failed"]),
  error: z.string().nullable(),
  question: z.string(),
  output: z
    .object({
      answer: z.string(),
      evidence: Hit.nullable(),
      changes: z.array(
        z.object({
          n: z.number(),
          section: z.number(),
          before: z.string(),
          after: z.string(),
          reason: z.string(),
        }),
      ),
    })
    .nullable(),
});
type Task = z.infer<typeof Job>;
type Picked = {
  n: number;
  section: number;
  offset: number;
  versions: number[];
  selected: string;
};

export function selectedRange(): Picked | undefined {
  const s = window.getSelection();
  if (!s || s.rangeCount !== 1 || s.isCollapsed) return;
  const r = s.getRangeAt(0);
  const node = r.startContainer;
  const p = (
    node instanceof Element ? node : node.parentElement
  )?.closest<HTMLElement>(".passage p[data-version]");
  if (!p || !p.contains(r.endContainer)) return;
  const raw = r.toString(),
    selected = raw.trim();
  if (!selected) return;
  const prefix = r.cloneRange();
  prefix.selectNodeContents(p);
  prefix.setEnd(r.startContainer, r.startOffset);
  return {
    n: Number(p.dataset.n),
    section: Number(p.dataset.section),
    versions: [Number(p.dataset.version)],
    selected,
    offset: Array.from(prefix.toString() + raw.slice(0, raw.indexOf(selected)))
      .length,
  };
}

export function chapterText(ch: {
  n: number;
  title: string;
  items: string[];
  paragraphs: string[];
  references?: Record<string, string>;
}) {
  return [
    cn(ch.n) + "　" + ch.title,
    ...ch.items.map((item, i) => {
      const source = ch.references?.[String(i + 1)];
      return (
        ch.n +
        "." +
        (i + 1) +
        "　" +
        item +
        "\n" +
        ch.paragraphs[i] +
        (source ? "\n出处：" + source : "")
      );
    }),
  ].join("\n\n");
}

export function CopyButton({
  id,
  n = 0,
  text,
}: {
  id: string;
  n?: number;
  text: string;
}) {
  const [manual, setManual] = useState(false),
    [status, setStatus] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      setManual(true);
      return;
    }
    setStatus("已复制");
    try {
      await api("/reports/" + id + "/copy", z.object({ ok: z.boolean() }), {
        n,
      });
    } catch {
      setStatus("已复制到剪贴板");
    }
  }
  return (
    <>
      <button className="secondary" onClick={copy}>
        <Copy size={16} />
        {n ? "复制本章" : "复制全文"}
      </button>
      {status && <small role="status">{status}</small>}
      {manual && (
        <Modal title="手动复制" onClose={() => setManual(false)}>
          <p className="description">
            浏览器未允许自动复制。请选中下方文字，使用系统复制功能。
          </p>
          <textarea
            className="manualCopy"
            aria-label="待复制正文"
            readOnly
            value={text}
            onFocus={(e) => e.target.select()}
          />
        </Modal>
      )}
    </>
  );
}

export function Assistant({
  id,
  linked,
  versions,
  onApply,
}: {
  id: string;
  linked: boolean;
  versions?: number[];
  onApply: () => void;
}) {
  const path = "/reports/" + id + "/assistant";
  const [jobs, setJobs] = useState<Task[]>([]),
    [open, setOpen] = useState(false),
    [confirm, setConfirm] = useState(false),
    [busy, setBusy] = useState(false);
  const [question, setQuestion] = useState(""),
    [error, setError] = useState(""),
    [readError, setReadError] = useState(""),
    [picked, setPicked] = useState<Picked>(),
    [hit, setHit] = useState<z.infer<typeof Hit>>();
  const [refresh, setRefresh] = useState(0);
  const lock = useRef(false),
    epoch = useRef(0);
  const running = jobs.some((j) => j.state === "running");
  const pending = jobs.some(
    (j) => j.state === "ready" && j.output?.changes.length,
  );
  useEffect(() => {
    function select() {
      setPicked(selectedRange());
    }
    document.addEventListener("selectionchange", select);
    return () => document.removeEventListener("selectionchange", select);
  }, []);
  useEffect(() => {
    let stop = false,
      timer: ReturnType<typeof setTimeout>;
    async function read() {
      if (lock.current || stop) return;
      const seq = ++epoch.current;
      clearTimeout(timer);
      try {
        const list = await api(path, Job.array());
        if (stop || seq !== epoch.current) return;
        setJobs(list);
        setReadError("");
        if (list.some((j) => j.state === "running"))
          timer = setTimeout(read, 1400);
      } catch (e) {
        if (!stop && seq === epoch.current) {
          setReadError(message(e));
          timer = setTimeout(read, 6000);
        }
      }
    }
    void read();
    window.addEventListener("online", read);
    return () => {
      stop = true;
      clearTimeout(timer);
      window.removeEventListener("online", read);
    };
  }, [path, refresh, open]);
  async function submit(data: unknown, job?: Task) {
    if (lock.current || running) return;
    lock.current = true;
    epoch.current++;
    setBusy(true);
    setError("");
    setOpen(true);
    setConfirm(false);
    setPicked(undefined);
    try {
      const updated = await api(
        job ? path + "/" + job.id + "/decision" : path,
        Job,
        data,
        crypto.randomUUID(),
      );
      setJobs((old) => [updated, ...old.filter((j) => j.id !== updated.id)]);
      if (updated.action === "ask") setQuestion("");
      if (updated.state === "applied") {
        setOpen(false);
        onApply();
      }
    } catch (e) {
      setError(message(e));
    } finally {
      lock.current = false;
      setBusy(false);
      setRefresh((v) => v + 1);
    }
  }
  const blocked = busy || running;
  return (
    <>
      <button
        className="secondary"
        onClick={() => {
          setOpen(true);
          setError("");
        }}
      >
        <Sparkles size={16} />
        写作助手{running ? " · 处理中" : pending ? " · 待审阅" : ""}
      </button>
      {versions && (
        <button
          className="secondary"
          disabled={blocked}
          onClick={() => setConfirm(true)}
        >
          <WandSparkles size={16} />
          一键优化
        </button>
      )}
      {picked && !open && !confirm && (
        <div
          className="selectionTools"
          role="toolbar"
          aria-label="改写选中文字"
          onMouseDown={(e) => e.preventDefault()}
        >
          {(["polish", "expand", "shorten"] as const).map((action) => (
            <button
              disabled={blocked}
              key={action}
              onClick={() => submit({ action, ...picked })}
            >
              {labels[action]}
            </button>
          ))}
        </div>
      )}
      {confirm && (
        <Modal title="优化九章全文" onClose={() => setConfirm(false)}>
          <p className="description">
            检查全文的术语、单位和行文衔接，预计需要 1–3
            分钟。你可以逐条查看建议，确认后才会替换原文。
          </p>
          <div className="actions">
            <button className="secondary" onClick={() => setConfirm(false)}>
              取消
            </button>
            <button
              className="primary"
              disabled={blocked}
              onClick={() =>
                submit({ action: "optimize", versions, confirmed: true })
              }
            >
              开始优化
            </button>
          </div>
        </Modal>
      )}
      {open && (
        <Modal title="写作助手" onClose={() => setOpen(false)}>
          <div className="assistantPanel">
            {!INTERNAL_TEXT && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (question.trim())
                    void submit({ action: "ask", question: question.trim() });
                }}
              >
                <label htmlFor="askQuestion">知识问答</label>
                <small>
                  仅在本机检索{linked ? "本报告关联资料" : "我的知识库"}
                </small>
                <textarea
                  id="askQuestion"
                  rows={2}
                  value={question}
                  maxLength={800}
                  onChange={(e) => setQuestion(e.target.value)}
                  disabled={busy}
                  placeholder="例如，项目研究范围包括哪些内容？"
                />
                <button
                  className="primary"
                  disabled={blocked || !question.trim()}
                >
                  提问
                </button>
              </form>
            )}
            <Notice text={error || readError} />
            {readError && (
              <button
                className="textbtn"
                onClick={() => setRefresh((x) => x + 1)}
              >
                重新读取
              </button>
            )}
            {busy && <p role="status">正在提交…</p>}
            {!jobs.length && !readError && !busy && (
              <p>
                选中同一小节内的正文，即可润色、扩写或缩写。操作建议会保存在这份报告里。
              </p>
            )}
            {jobs.map((j, i) => {
              const evidence = j.output?.evidence,
                changes = j.output?.changes ?? [];
              const review = j.state === "ready" && changes.length > 0;
              return (
                <details
                  className="suggestion"
                  key={j.id}
                  open={i === 0 || j.state === "running"}
                >
                  <summary>
                    {labels[j.action]} ·{" "}
                    {j.state === "applied"
                      ? "已替换"
                      : j.state === "discarded"
                        ? "已放弃"
                        : j.state === "failed"
                          ? "未完成"
                          : j.state === "running"
                            ? "处理中"
                            : review
                              ? changes.length + " 处待审阅"
                              : "已完成"}
                  </summary>
                  {j.state === "running" && (
                    <p role="status">正在生成建议，稍后可回来查看。</p>
                  )}
                  {j.question && <strong>{j.question}</strong>}
                  {j.error && <Notice text={j.error} />}
                  {j.output?.answer && <p>{j.output.answer}</p>}
                  {evidence && (
                    <button
                      className="textbtn"
                      onClick={() => setHit(evidence)}
                    >
                      <BookOpen size={16} />
                      {evidence.name} ·{" "}
                      {evidence.kind === "pdf" ? "第" : "预览第"}
                      {evidence.page}页
                    </button>
                  )}
                  {changes.map((row) => (
                    <section
                      className="revisionPair"
                      key={row.n + "." + row.section}
                    >
                      <h3>
                        {row.n}.{row.section}　{row.reason}
                      </h3>
                      <p>
                        <b>原文</b>
                        {row.before}
                      </p>
                      <p>
                        <b>建议</b>
                        {row.after}
                      </p>
                    </section>
                  ))}
                  {review && (
                    <>
                      <p>
                        请核对事实。替换会保存新版本，移除改动段落的旧引用，改动章节需重新采纳。
                      </p>
                      <div className="actions">
                        <button
                          disabled={blocked}
                          className="secondary"
                          onClick={() => submit({ decision: "discard" }, j)}
                        >
                          放弃建议
                        </button>
                        <button
                          disabled={blocked}
                          className="primary"
                          onClick={() => submit({ decision: "apply" }, j)}
                        >
                          确认替换
                          {changes.length > 1
                            ? "全部 " + changes.length + " 处"
                            : ""}
                        </button>
                      </div>
                    </>
                  )}
                </details>
              );
            })}
          </div>
        </Modal>
      )}
      {hit && <Source hit={hit} close={() => setHit(undefined)} />}
    </>
  );
}
