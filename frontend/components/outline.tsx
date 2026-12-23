"use client";
import { INTERNAL_TEXT } from "@/lib/internal";
import { useEffect, useRef, useState } from "react";
import ProjectForm from "./project-form";
export { Confirmation } from "./project-form";
import {
  api,
  ApiError,
  Detail,
  Input,
  generate,
  message,
  modes,
  Report,
} from "@/lib/api";
import { Picker, attach } from "./library";
import OutlineEditor from "./outline-editor";
import { Back, Notice } from "./common";

const labels = {
  name: "项目名称",
  client: "客户",
  location: "建设地点",
  scale: "建设规模",
  technology: "技术路线",
};
const problems: Record<string, string> = {
  INTERRUPTED: "上次生成中断，项目描述已保留。",
  UNSETTLED: "上一笔用量待核对，已暂停付费请求。",
  BUDGET: "预计超出预算，已暂停。",
  TIMEOUT: "大纲生成超时，请稍后重试。",
  REFERENCE: "大纲中有未核实的信息，请核对项目描述后重试。",
  QUALITY: "大纲内容不完整，请核对项目描述后重试。",
  AUTH: "暂时无法生成大纲，请联系管理员。",
  NETWORK: "暂时无法生成大纲，请稍后重试。",
  LOCAL_MODEL: "暂时无法生成大纲，项目资料未外发。",
  NO_MATCH: "未检索到匹配资料，请检查参考资料。",
  UNGROUNDED: "大纲与需求不一致，未保存本次结果。",
};

function Result({
  report,
  onSaved,
  startEditing,
}: {
  startEditing: boolean;
  report: Report;
  onSaved: (saved: Report) => void;
}) {
  const result = report.result;
  if (!result) return null;
  return (
    <div className="reading">
      <aside className="panel">
        <div className="report-side-content">
          <h2>项目信息</h2>
          <dl>
            {(Object.keys(labels) as (keyof typeof labels)[]).map((key) => (
              <div key={key}>
                <dt>{labels[key]}</dt>
                <dd className={result.info[key] === "待补充" ? "missing" : ""}>
                  {result.info[key]}
                </dd>
              </div>
            ))}
          </dl>
          {!INTERNAL_TEXT &&
            report.mode === "real" &&
            !report.outline_locked && (
              <Picker
                description={report.description}
                ids={report.source_ids ?? []}
                minimum={report.local_outline}
                apply={async (ids) => onSaved(await attach(report, ids))}
              />
            )}
        </div>
      </aside>
      <OutlineEditor
        key={report.id}
        report={report}
        onSaved={onSaved}
        startEditing={startEditing}
      />
    </div>
  );
}
export default function Outline({
  id: routeId,
  inline = false,
  fresh,
  first,
  onCreated,
  startEditing = false,
}: {
  id?: string;
  inline?: boolean;
  fresh?: { draft: Input; samples: string[] };
  first?: boolean;
  onCreated?: (id: string) => void;
  startEditing?: boolean;
}) {
  const [report, setReport] = useState<Report>(),
    [error, setError] = useState("");
  const id = routeId ?? report?.id ?? "";
  const [pending, setPending] = useState(false),
    [stream, setStream] = useState(""),
    [uncertain, setUncertain] = useState(false);
  const controller = useRef<AbortController | null>(null);
  const submissionError = useRef("");
  const path = "/reports/" + id;
  useEffect(() => {
    let active = true,
      timer: ReturnType<typeof setTimeout>,
      delay = 2000;
    if (pending || !id) return;
    async function load() {
      if (!/^[a-f0-9]{32}$/.test(id)) {
        setError("报告地址无效。");
        return;
      }
      try {
        const data = await api(path, Detail);
        if (!active) return;
        setReport(data);
        setUncertain(false);
        if (data.status === "running" || data.status === "ready")
          submissionError.current = "";
        setError(submissionError.current);
        if (data.status !== "running") return;
        delay = 2000;
      } catch (e) {
        if (!active) return;
        setError(message(e));
        if (e instanceof ApiError && [401, 403, 404].includes(e.status)) {
          setReport(undefined);
          return;
        }
        delay = Math.min(delay * 2, 15000);
      }
      timer = setTimeout(load, document.hidden ? 15000 : delay);
    }
    void load();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [id, path, pending]);
  useEffect(() => () => controller.current?.abort(), []);
  function commit(saved: Report, confirmed: boolean, workspaceHub: boolean) {
    if (!routeId && !report) {
      window.history.replaceState(null, "", "/reports?report=" + saved.id);
      onCreated?.(saved.id);
    }
    setReport(saved);
    setError("");
    submissionError.current = "";
    window.dispatchEvent(new Event("reports-changed"));
    if (confirmed) void start(saved, workspaceHub);
  }
  async function start(report: Report, workspaceHub: boolean) {
    if (controller.current) return;
    submissionError.current = "";
    setPending(true);
    setError("");
    setStream("");
    const ctrl = new AbortController();
    controller.current = ctrl;
    try {
      const data = await generate(report, ctrl.signal, setStream, workspaceHub);
      setReport(data);
    } catch (e) {
      setUncertain(true);
      submissionError.current = ctrl.signal.aborted
        ? "已停止等待，请核对项目状态后再试。"
        : message(e);
      setError(submissionError.current);
    } finally {
      controller.current = null;
      setPending(false);
      window.dispatchEvent(new Event("reports-changed"));
    }
  }
  const running = pending || report?.status === "running" || uncertain;
  const lines = stream
    .split("\n")
    .slice(1)
    .filter((s) => s.trim())
    .map((s) => s.replace(/^#+\s*/, ""));
  const Container = inline ? "div" : "main";
  const failed = report?.status === "failed";
  return (
    <Container className={inline ? "inline-outline" : "sheet"}>
      <div
        className={
          report?.result ? "report-frame" : inline ? undefined : "wrap"
        }
      >
        {!inline && <Back />}
        {!running &&
        ((!report && fresh) || report?.status === "draft" || failed) ? (
          <ProjectForm
            key={report?.id ?? "scratch"}
            report={report}
            initial={report ? undefined : fresh?.draft}
            samples={report ? [] : (fresh?.samples ?? [])}
            first={first}
            onCommit={commit}
            problem={
              error ||
              (failed
                ? !INTERNAL_TEXT &&
                  !report?.local_outline &&
                  report?.mode === "real" &&
                  ["TIMEOUT", "INTERRUPTED"].includes(report.error ?? "")
                  ? "大纲生成中断，请核对用量后重试。"
                  : (problems[report?.error ?? ""] ??
                    "上次生成未完成，项目需求已保留。")
                : "")
            }
          />
        ) : !report ? (
          error ? (
            <Notice text={error} />
          ) : (
            <p>正在读取报告…</p>
          )
        ) : (
          <>
            <section className="composer saved">
              <div className="compose-heading">
                <h1>项目需求</h1>
                <span role="status">
                  {report.mode === "real" ? "已保存" : modes[report.mode]}
                </span>
                <a href="/reports#project-input">新建报告</a>
              </div>
              <textarea
                id="project-input"
                aria-label="项目需求"
                value={report.description}
                rows={3}
                readOnly
              />
              <Notice text={error} />
              {!report.result && running && (
                <section className="generation">
                  <h2 role="status">
                    {uncertain ? "正在核对进度" : "正在生成大纲"}
                  </h2>
                  {pending && (
                    <>
                      {lines.length > 0 && (
                        <div className="preview">
                          {lines.map((line, i) => (
                            <p key={i}>{line}</p>
                          ))}
                        </div>
                      )}
                      <div className="actions">
                        <p>停止等待不会撤销已提交的任务。</p>
                        <button
                          className="secondary"
                          onClick={() => controller.current?.abort()}
                        >
                          停止等待
                        </button>
                      </div>
                    </>
                  )}
                </section>
              )}
            </section>
            {report.result && (
              <Result
                report={report}
                onSaved={setReport}
                startEditing={startEditing}
              />
            )}
          </>
        )}
      </div>
    </Container>
  );
}
