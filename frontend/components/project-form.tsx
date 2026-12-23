"use client";
import { INTERNAL_TEXT } from "@/lib/internal";
import { useState, useEffect, useRef } from "react";
import { ArrowRight, Lightbulb, Sparkles, ShieldCheck } from "lucide-react";
import {
  api,
  ApiError,
  Config,
  Detail,
  Draft,
  Input,
  message,
  modes,
  Report,
} from "@/lib/api";
import { Modal, Notice } from "./common";

import { Picker, attach } from "./library";
type GenerationMode = Report["mode"] | "workspace_hub" | "local";

export function Confirmation({
  mode,
  onClose,
  onConfirm,
  busy = false,
}: {
  mode: GenerationMode;
  onClose: () => void;
  onConfirm: () => void;
  busy?: boolean;
}) {
  const [checked, setChecked] = useState(false);
  const demo = mode === "demo",
    workspaceHub = mode === "workspace_hub",
    hub = workspaceHub || mode === "aihubmix";
  return (
    <section className="generation">
      <h2>确认生成大纲</h2>
      {INTERNAL_TEXT ? (
        <p>将根据项目描述生成九章大纲。生成正文前，你可以调整章节和小节。</p>
      ) : mode === "local" ? (
        <p>
          根据项目需求和所选资料在本机检索并生成大纲。资料不会外发，不产生费用。
        </p>
      ) : demo ? (
        <p>使用离线模板生成示例大纲，不产生费用。</p>
      ) : (
        <>
          <p>
            {workspaceHub
              ? "将本次项目需求文字发送至 AIHubMix 境外处理"
              : hub
                ? "将本页原样虚构需求发送至 AIHubMix 境外处理"
                : "将本页项目需求发送至北京百炼境内处理"}
            ，用于提取项目信息和生成九章大纲。不会发送附件或其他报告。
          </p>
          <p>
            本次预留 {hub ? "0.20" : "0.12"} 元，按用量核算。单份限 5 元，每月限
            100 元，不自动重试。
          </p>
          <label className="consent">
            <input
              type="checkbox"
              disabled={busy}
              checked={checked}
              onChange={(e) => setChecked(e.target.checked)}
            />
            {workspaceHub
              ? "我确认内容公开或已获授权并脱敏，允许出境，同意本次发送并计费"
              : hub
                ? "我同意本条虚构样例经境外处理并计费"
                : "我确认内容公开或已授权脱敏，同意发送并计费"}
          </label>
        </>
      )}
      <div className="actions">
        <button className="secondary" disabled={busy} onClick={onClose}>
          暂不生成
        </button>
        <button
          disabled={
            busy || (!INTERNAL_TEXT && mode !== "local" && !demo && !checked)
          }
          className="primary"
          onClick={onConfirm}
        >
          {busy ? "提交中…" : demo ? "生成示例大纲" : "确认生成"}
        </button>
      </div>
    </section>
  );
}
type Intent = "scratch" | "check" | "save" | "confirm" | "next";

export default function ProjectForm({
  report,
  initial,
  samples,
  first,
  problem,
  onCommit,
}: {
  report?: Report;
  initial?: Input;
  samples: string[];
  first?: boolean;
  problem: string;
  onCommit: (saved: Report, confirmed: boolean, workspaceHub: boolean) => void;
}) {
  const [value, setValue] = useState<Input>(
    () =>
      initial ?? {
        description: report?.description ?? "",
        request_id: "",
        sample: null,
      },
  );
  const [ids, setIds] = useState<string[]>(
    report?.source_ids ?? initial?.source_ids ?? [],
  );
  const [savedByClick, setSavedByClick] = useState(false);
  const [hint, setHint] = useState(initial?.description ? "草稿已保存" : "");
  const [error, setError] = useState("");
  const [modal, setModal] = useState<"examples" | "next" | null>(() =>
    initial?.description.trim() &&
    typeof window !== "undefined" &&
    location.hash === "#project-input"
      ? "next"
      : null,
  );
  const [busy, setBusy] = useState<Intent | null>(null);
  const [confirmation, setConfirmation] = useState<GenerationMode | null>(null);
  const [blocked, setBlocked] = useState(false);
  const locked =
    !!report && (report.status !== "draft" || report.mode !== "real");
  const description = value.description.trim();
  const dirty = report
    ? description !== report.description ||
      JSON.stringify(ids) !== JSON.stringify(report.source_ids ?? [])
    : hint === "正在保存…" || hint === "草稿未保存";
  const input = useRef<HTMLTextAreaElement>(null);
  const inFlight = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const queue = useRef(Promise.resolve());
  const previous = useRef(initial);
  const version = useRef(0);
  const active = useRef(true);

  useEffect(() => {
    active.current = true;
    const fresh = () => {
      if (!inFlight.current) setModal("next");
    };
    if (initial) window.addEventListener("new-project", fresh);
    return () => {
      active.current = false;
      clearTimeout(timer.current);
      window.removeEventListener("new-project", fresh);
    };
  }, [initial]);

  useEffect(() => {
    if (!dirty && !busy) return;
    const leave = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = true;
    };
    window.addEventListener("beforeunload", leave);
    return () => window.removeEventListener("beforeunload", leave);
  }, [dirty, busy]);

  function saveScratch(next: Input) {
    const task = queue.current.then(async () => {
      if (
        previous.current?.description === next.description &&
        previous.current.sample === next.sample &&
        JSON.stringify(previous.current.source_ids ?? []) ===
          JSON.stringify(next.source_ids ?? [])
      )
        return;
      const saved = await api("/draft", Draft, {
        ...next,
        previous_description: previous.current?.description ?? "",
        previous_sources: previous.current?.source_ids ?? [],
      });
      previous.current = saved;
    });
    queue.current = task.catch(() => {});
    return task;
  }

  function change(text: string, sample: number | null = null) {
    setConfirmation(null);
    setBlocked(false);
    setError("");
    const next = { ...value, description: text, sample };
    setValue(next);
    if (report) return;
    setSavedByClick(false);
    setHint("正在保存…");
    const revision = ++version.current;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      saveScratch(next)
        .then(() => {
          if (revision === version.current) setHint(text ? "草稿已保存" : "");
        })
        .catch((e) => {
          if (revision === version.current) {
            setHint("草稿未保存");
            setError(message(e));
          }
        });
    }, 350);
  }

  async function submit(intent: Intent) {
    if (inFlight.current) return;
    if (!description) {
      setError("请先描述项目需求。");
      input.current?.focus();
      return;
    }
    if (intent === "confirm" && !confirmation) return;
    inFlight.current = true;
    setBusy(intent);
    setBlocked(false);
    setError("");
    setModal(null);
    clearTimeout(timer.current);
    ++version.current;
    let stored = !!report;
    try {
      if (!report) {
        await saveScratch(value);
        if (!active.current) return;
        stored = true;
        setHint("草稿已保存");
      }
      if (intent === "scratch") {
        setSavedByClick(true);
        return;
      }
      if (intent === "check" && ids.length) {
        setConfirmation("local");
        return;
      }
      const sample =
        value.sample !== null && samples[value.sample] === value.description;
      let mode: Report["mode"] = report?.mode ?? "real";
      if (intent === "check" || (!report && sample && intent !== "confirm")) {
        const config = await api("/config", Config);
        if (!active.current) return;
        if (Boolean(config.internal_text) !== INTERNAL_TEXT)
          throw new ApiError("请重新登录后继续。");
        if (!report && sample && config.verification)
          mode = config.aihubmix_available ? "aihubmix" : "demo";
        if (intent === "check") {
          const workspaceHub = mode === "real" && config.workspace_hub;
          const available = workspaceHub
            ? config.aihubmix_available
            : mode === "real"
              ? config.real_available
              : config.verification &&
                (mode === "demo" || config.aihubmix_available);
          setBlocked(!available);
          setConfirmation(
            available ? (workspaceHub ? "workspace_hub" : mode) : null,
          );
          return;
        }
      }
      if (intent === "confirm" && confirmation)
        mode =
          confirmation === "workspace_hub" || confirmation === "local"
            ? "real"
            : confirmation;
      let saved: Report;
      if (!report) {
        saved = await api(
          "/reports",
          Detail,
          { description, mode },
          value.request_id,
        );
      } else if (dirty && description !== report.description) {
        saved = await api("/reports/" + report.id + "/requirements", Detail, {
          description,
          previous_description: report.description,
        });
      } else saved = report;
      if (!active.current) return;
      if (
        saved.description !== description ||
        saved.mode !== mode ||
        (report && saved.id !== report.id)
      )
        throw new ApiError("需求已变化，请核对后再试。");
      if (
        !report &&
        saved.source_ids?.length &&
        JSON.stringify(saved.source_ids) !== JSON.stringify(ids)
      )
        throw new ApiError("已有同名需求关联了资料，请在我的报告打开并核对。");
      if (
        !INTERNAL_TEXT &&
        saved.mode === "real" &&
        (saved.status === "draft" || saved.status === "failed")
      )
        saved = await attach(saved, ids);
      if (intent === "next") {
        setIds([]);
        const blank = {
          description: "",
          request_id: crypto.randomUUID(),
          sample: null,
        };
        previous.current = blank;
        setSavedByClick(false);
        setValue(blank);
        setHint("");
        setConfirmation(null);
        window.dispatchEvent(new Event("reports-changed"));
        window.history.replaceState(null, "", "/reports");
        requestAnimationFrame(() => input.current?.focus());
        return;
      }
      setValue({ ...value, description: saved.description });
      setConfirmation(null);
      onCommit(
        saved,
        intent === "confirm" &&
          (saved.status === "draft" || saved.status === "failed"),
        intent === "confirm" && confirmation === "workspace_hub",
      );
    } catch (e) {
      if (!stored) setHint("草稿未保存");
      setConfirmation(null);
      setError(message(e));
    } finally {
      inFlight.current = false;
      setBusy(null);
    }
  }

  useEffect(() => {
    if (!confirmation) return;
    const frame = requestAnimationFrame(() =>
      input.current?.parentElement
        ?.querySelector(".generation")
        ?.scrollIntoView({ block: "nearest" }),
    );
    return () => cancelAnimationFrame(frame);
  }, [confirmation]);
  const status = report
    ? report.mode !== "real"
      ? modes[report.mode]
      : dirty
        ? "未保存"
        : "已保存"
    : hint;
  const readOnly = locked || !!busy;
  const heading = report
    ? "项目需求"
    : description &&
        initial?.description.trim() &&
        initial.request_id === value.request_id
      ? "继续草稿"
      : "新建可研报告";
  return (
    <section
      className={
        "composer project-form" +
        (report ? " saved" : first || initial?.description ? "" : " compact")
      }
    >
      <div className="compose-heading">
        <h1 className={!report && description ? "editor-label" : undefined}>
          {heading}
        </h1>
        <span
          role="status"
          className={
            !report && status === "草稿已保存" && !savedByClick
              ? "editor-label"
              : undefined
          }
        >
          {status}
        </span>
        {report ? (
          <a href="/reports#project-input">新建报告</a>
        ) : description && !confirmation ? (
          <button
            className="file-draft"
            disabled={!!busy}
            onClick={() => submit("save")}
          >
            {busy === "save" || busy === "next" ? "正在保存…" : "存入我的报告"}
          </button>
        ) : null}
      </div>
      <div className="compose-body">
        <textarea
          id="project-input"
          ref={input}
          aria-label="项目需求"
          data-scratch={!report}
          readOnly={readOnly}
          rows={3}
          maxLength={2000}
          placeholder="描述项目名称、建设地点、规模与技术路线，生成九章可研大纲…"
          value={value.description}
          onChange={(e) => change(e.target.value)}
          onKeyDown={(e) => {
            if (
              (e.metaKey || e.ctrlKey) &&
              e.key === "Enter" &&
              !e.nativeEvent.isComposing
            ) {
              e.preventDefault();
              if (!confirmation) void submit("check");
            }
          }}
        />
        {INTERNAL_TEXT && !confirmation && (
          <small className="internal-note">
            <ShieldCheck size={15} aria-hidden="true" />
            请仅填写公开或已获授权并脱敏的项目资料。
          </small>
        )}
        {!INTERNAL_TEXT &&
          (!report || report.mode === "real") &&
          !confirmation && (
            <Picker
              description={description}
              ids={ids}
              minimum={report?.local_outline}
              disabled={(readOnly && report?.status !== "failed") || !!busy}
              apply={async (next) => {
                if (!report) {
                  clearTimeout(timer.current);
                  ++version.current;
                  const updated = { ...value, source_ids: next, sample: null };
                  await saveScratch(updated);
                  setSavedByClick(false);
                  setValue(updated);
                  setHint("草稿已保存");
                }
                setIds(next);
                setBlocked(false);
                setConfirmation(null);
              }}
            />
          )}
        <Notice text={error || problem} />
        {confirmation ? (
          <Confirmation
            mode={confirmation}
            busy={!!busy}
            onClose={() => {
              setConfirmation(null);
              input.current?.focus();
            }}
            onConfirm={() => submit("confirm")}
          />
        ) : (
          <div className="tools">
            {!report && samples.length > 0 && (
              <button
                className="textbtn"
                disabled={!!busy}
                onClick={() => setModal("examples")}
              >
                <Lightbulb size={19} />
                使用示例
              </button>
            )}
            {blocked ? (
              <span className="generation-error" role="alert">
                {report && report.mode !== "real"
                  ? "此样例仅供查阅"
                  : "暂时无法生成"}
              </span>
            ) : (
              <span>{value.description.length} / 2000</span>
            )}
            {!report && (
              <button
                className="save-scratch"
                disabled={!!busy || !description}
                aria-busy={busy === "scratch"}
                title="保存当前草稿，留在本页继续填写"
                onClick={() => submit("scratch")}
              >
                {busy === "scratch" ? "保存中…" : "存草稿"}
              </button>
            )}
            {report && !locked && dirty && (
              <button
                className="textbtn"
                disabled={!!busy}
                onClick={() => submit("save")}
              >
                {busy === "save" ? "正在保存…" : "保存修改"}
              </button>
            )}
            <button
              className="primary"
              disabled={!!busy}
              aria-busy={busy === "check"}
              title="先生成九章大纲（⌘ / Ctrl + Enter）"
              onClick={() => submit("check")}
            >
              {!report && <Sparkles size={17} aria-hidden="true" />}
              {report?.status === "failed" ? "重新生成" : "生成报告"}
              {report && <ArrowRight size={20} />}
            </button>
          </div>
        )}
      </div>
      {modal === "examples" && (
        <Modal title="选择示例项目" onClose={() => setModal(null)}>
          <p>
            {description
              ? "选择后会替换当前需求并保存草稿。"
              : "填入后可以继续修改，不会自动生成。"}
          </p>
          <div className="examples">
            {samples.map((s, i) => (
              <button
                key={s}
                onClick={() => {
                  change(s, i);
                  setModal(null);
                }}
              >
                {s}
              </button>
            ))}
          </div>
        </Modal>
      )}
      {modal === "next" && (
        <Modal title="保留当前草稿？" onClose={() => setModal(null)}>
          <p className="description">保存后可以从“我的报告”继续填写。</p>
          <div className="actions">
            <button className="secondary" onClick={() => setModal(null)}>
              继续编辑
            </button>
            <button className="primary" onClick={() => submit("next")}>
              保存并新建
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
