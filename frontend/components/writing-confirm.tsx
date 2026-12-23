"use client";
import { INTERNAL_TEXT } from "@/lib/internal";
import { useState, useRef } from "react";
import { redirect } from "next/navigation";
import { ArrowRight } from "lucide-react";
import { Report, message } from "@/lib/api";
import { Generation, scope, sendGeneration, cn } from "@/lib/writing";
import { Modal, Notice } from "./common";

export function WritingConfirm({
  report,
  action,
  busy,
  cancel,
  submit,
}: {
  report: Report;
  action: Generation;
  busy: boolean;
  cancel: () => void;
  submit: () => void;
}) {
  const [checked, setChecked] = useState(false);
  const local = !!report.source_ids?.length;
  const demo = report.mode === "demo";
  const count = scope(action);
  const retry = action.kind === "retry" ? action.chapter : null;
  const title = retry
    ? (retry.version ? "重写" : "重试") + cn(retry.n)
    : action.kind === "start"
      ? "确认大纲并生成全文"
      : "继续生成未开始的章节";
  return (
    <Modal
      title={title}
      onClose={() => {
        if (!busy) cancel();
      }}
    >
      <div className="consentBody">
        <strong>
          {report.result?.info.name} ·{" "}
          {report.revision ? "第 " + report.revision + " 次修订" : "初稿"}
          {action.kind === "start" && report.result && (
            <>
              {" "}
              · 9 章{" "}
              {report.result.chapters.reduce(
                (n, c) => n + c.items.length,
                0,
              )}{" "}
              节
            </>
          )}
        </strong>
        <p>
          {retry
            ? retry.title + "。仅处理这一章，成功后旧版可回看，采纳需重新确认。"
            : action.kind === "start"
              ? "确认后锁定这版大纲，按当前小节顺序逐章撰写。"
              : "已完成的章节将保留。"}
        </p>
        {INTERNAL_TEXT && report.internal_text ? (
          <p>
            将根据项目描述和已确认的大纲生成 {count}{" "}
            章。请核对并完善标为“待补充”的内容。
          </p>
        ) : local ? (
          <p>
            仅在本机检索所选的 {report.source_ids?.length} 份资料并生成 {count}{" "}
            章。不会外发或产生模型费用。
          </p>
        ) : demo ? (
          <p>使用离线模板生成示例正文，资料不会外发，不产生费用。</p>
        ) : (
          <>
            <p>
              仅向 AIHubMix
              发送项目字段、完整大纲（含手动修改）、已完成章标题及当章要点。可能经境外处理。不发送正文或附件。
            </p>
            <details>
              <summary>核对将发送的内容</summary>
              <div className="scopeList">
                <p>{Object.values(report.result?.info ?? {}).join(" · ")}</p>
                {report.result?.chapters.map((ch, i) => (
                  <div key={i}>
                    <strong>
                      {cn(i + 1)}　{ch.title}
                    </strong>
                    <p>{ch.items.join(" / ")}</p>
                  </div>
                ))}
              </div>
            </details>
            <p className="fee">
              共 {count} 次，每次预留 0.20 元，最多预留{" "}
              {(count * 0.2).toFixed(2)} 元。按量计费，失败不自动重试。
            </p>
            <label>
              <input
                disabled={busy}
                type="checkbox"
                checked={checked}
                onChange={(e) => setChecked(e.target.checked)}
              />
              我确认上述文字公开或已获授权脱敏，允许出境处理并同意本次费用。
            </label>
          </>
        )}
      </div>
      <div className="actions">
        <button disabled={busy} className="secondary" onClick={cancel}>
          取消
        </button>
        <button
          className="primary"
          disabled={
            busy || (!report.internal_text && !local && !demo && !checked)
          }
          onClick={submit}
        >
          {busy ? "提交中…" : demo ? "生成示例正文" : "确认生成"}
        </button>
      </div>
    </Modal>
  );
}
export function StartWriting({ report }: { report: Report }) {
  const [open, setOpen] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const lock = useRef(false);
  const [started, setStarted] = useState(false);
  const href = "/reports/" + report.id + "/write";
  if (started) redirect(href);
  if (report.outline_locked)
    return (
      <a className="writeStart primary" href={href}>
        查看正文 <ArrowRight size={17} />
      </a>
    );
  if (
    !report.internal_text &&
    !report.workspace_hub &&
    !report.source_ids?.length &&
    report.mode !== "demo"
  )
    return null;
  async function start() {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      await sendGeneration(report, { kind: "start" });
      setStarted(true);
    } catch (e) {
      setError(message(e) + " 如已提交，请先刷新核对进度。");
      setBusy(false);
      setOpen(false);
      lock.current = false;
    }
  }
  return (
    <>
      <button
        className="primary writeStart"
        disabled={busy}
        onClick={() => setOpen(true)}
      >
        {report.mode === "demo"
          ? "确认大纲并生成示例全文"
          : "确认大纲并生成全文"}
        <ArrowRight size={17} />
      </button>
      <Notice text={error} />
      {open && (
        <WritingConfirm
          report={report}
          action={{ kind: "start" }}
          busy={busy}
          cancel={() => setOpen(false)}
          submit={start}
        />
      )}
    </>
  );
}
