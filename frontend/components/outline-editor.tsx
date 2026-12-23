"use client";
import { useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  ArrowDown,
  GripVertical,
  PencilLine,
  Plus,
  Trash2,
} from "lucide-react";
import {
  api,
  canEditOutline,
  ApiError,
  Detail,
  message,
  Report,
} from "@/lib/api";
import { StartWriting } from "./writing-confirm";
import { Modal, Notice } from "./common";

type Chapters = NonNullable<Report["result"]>["chapters"];
type Edit = { revision: number; chapters: Chapters; original: Chapters };
type Position = { chapter: number; item: number };
type Dialog = "discard" | Position;
const number = (i: number, j: number) =>
  j < 0 ? "第" + "一二三四五六七八九"[i] + "章" : i + 1 + "." + (j + 1);

function issue(value: string, peers: string[]) {
  const text = value.trim();
  if (!text) return "请输入标题";
  if (Array.from(text).length > 160) return "标题最多 160 字";
  if (/[\p{Cc}]/u.test(text)) return "标题请使用单行文字";
  if (peers.filter((v) => v.trim() === text).length > 1)
    return "标题重复，请修改";
  return "";
}

function Title({
  label,
  value,
  error,
  change,
  edit,
  disabled,
}: {
  label: string;
  value: string;
  error: string;
  change?: (text: string) => void;
  edit?: () => void;
  disabled: boolean;
}) {
  if (!change)
    return edit ? (
      <button
        type="button"
        className="outline-text"
        onClick={edit}
        title="点击修改标题"
      >
        {value}
      </button>
    ) : (
      <div className="outline-text">{value}</div>
    );
  return (
    <div className="outline-field">
      <textarea
        rows={1}
        aria-label={label}
        value={value}
        placeholder="输入标题"
        disabled={disabled}
        aria-invalid={!!error}
        aria-describedby={error ? "issue-" + label : undefined}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing) {
            e.preventDefault();
            e.currentTarget.blur();
          }
        }}
        onChange={(e) => change(e.target.value)}
      />
      {error && <small id={"issue-" + label}>{error}</small>}
    </div>
  );
}

export default function OutlineEditor({
  report,
  onSaved,
  startEditing = false,
}: {
  startEditing?: boolean;
  report: Report;
  onSaved: (value: Report) => void;
}) {
  const editable = canEditOutline(report) && report.revision !== undefined;
  const [draft, setDraft] = useState<Edit | null>(() => {
    if (!startEditing || !editable || !report.result) return null;
    const chapters = report.result.chapters;
    return { revision: report.revision ?? 0, original: chapters, chapters };
  });
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [busy, setBusy] = useState(false);
  const [target, setTarget] = useState<Position | null>(null);
  const dragging = useRef<Position | null>(null);
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!startEditing) return;
    const frame = requestAnimationFrame(() =>
      panel.current?.scrollIntoView({ block: "start" }),
    );
    return () => cancelAnimationFrame(frame);
  }, [startEditing]);
  const saving = useRef(false);
  const lastRequest = useRef<{ body: string; key: string } | null>(null);
  const dirty =
    !!draft &&
    JSON.stringify(draft.chapters) !== JSON.stringify(draft.original);
  useEffect(() => {
    if (!dirty) return;
    function protect(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    window.addEventListener("beforeunload", protect);
    return () => window.removeEventListener("beforeunload", protect);
  }, [dirty]);
  if (!report.result) return null;
  const original = report.result.chapters;
  const chapters = draft?.chapters ?? original;

  const titles = chapters.map((ch) => ch.title);
  function focus(i: number, j: number) {
    requestAnimationFrame(() => {
      const field = panel.current?.querySelector<HTMLTextAreaElement>(
        'textarea[aria-label="' + number(i, j) + '标题"]',
      );
      if (field) {
        field.focus({ preventScroll: true });
        field.scrollIntoView({ block: "nearest" });
      }
    });
  }
  function begin(i = 0, j = -1) {
    if (!editable) return;
    setDraft({ revision: report.revision ?? 0, original, chapters: original });
    focus(i, j);
  }
  function update(i: number, patch: Partial<Chapters[number]>) {
    if (!draft || saving.current) return;
    if (!conflict) setError("");
    setDraft({
      ...draft,
      chapters: chapters.map((ch, n) => (n === i ? { ...ch, ...patch } : ch)),
    });
  }
  function move(i: number, from: number, to: number) {
    const items = [...chapters[i].items];
    if (
      from === to ||
      from < 0 ||
      to < 0 ||
      from >= items.length ||
      to >= items.length
    )
      return;
    items.splice(to, 0, ...items.splice(from, 1));
    update(i, { items });
    focus(i, to);
  }
  function remove(i: number, j: number) {
    if (chapters[i].items.length <= 1) return;
    update(i, { items: chapters[i].items.filter((_, n) => n !== j) });
    focus(i, Math.min(j, chapters[i].items.length - 2));
  }
  function finish() {
    if (startEditing)
      window.history.replaceState(null, "", "/reports?report=" + report.id);
    setDraft(null);
    setDialog(null);
    setConflict(false);
    setError("");
    lastRequest.current = null;
  }
  async function discard() {
    if (conflict) {
      setBusy(true);
      try {
        onSaved(await api("/reports/" + report.id, Detail));
      } catch (e) {
        setError(message(e));
        setDialog(null);
        return;
      } finally {
        setBusy(false);
      }
    }
    finish();
  }
  async function save() {
    if (!draft || !dirty || saving.current || conflict) return;
    const invalid = panel.current?.querySelector<HTMLTextAreaElement>(
      'textarea[aria-invalid="true"]',
    );
    if (invalid) {
      invalid.focus();
      invalid.scrollIntoView({ block: "center" });
      return;
    }
    const payload = {
      revision: draft.revision,
      chapters: chapters.map((ch) => ({
        title: ch.title.trim(),
        items: ch.items.map((s) => s.trim()),
      })),
    };
    const body = JSON.stringify(payload);
    if (lastRequest.current?.body !== body)
      lastRequest.current = { body, key: crypto.randomUUID() };
    saving.current = true;
    setBusy(true);
    setError("");
    try {
      const saved = await api(
        "/reports/" + report.id + "/outline",
        Detail,
        payload,
        lastRequest.current.key,
      );
      if (
        saved.id !== report.id ||
        saved.mode !== report.mode ||
        saved.status !== "ready" ||
        saved.revision === undefined ||
        JSON.stringify(saved.result?.chapters) !==
          JSON.stringify(payload.chapters)
      ) {
        setError("保存结果与当前大纲不一致，请核对。");
        return;
      }
      onSaved(saved);
      finish();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setConflict(true);
        setError("大纲版本已变化，当前修改仍保留。请核对最新版本。");
      } else setError(message(e));
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }
  return (
    <section
      className={"panel chapters outline-panel" + (draft ? " editing" : "")}
      ref={panel}
      aria-label="大纲内容"
      tabIndex={0}
    >
      <div className="outline-tools">
        <div className="outline-bar">
          <div className="outline-heading">
            <h2>可研报告大纲</h2>
            <span className="outline-count">共 {chapters.length} 章</span>
            <div className="outline-status" role="status">
              {busy
                ? "保存中…"
                : draft
                  ? dirty
                    ? "未保存"
                    : "编辑中"
                  : report.outline_locked
                    ? "已确认"
                    : !editable
                      ? "只读"
                      : report.revision
                        ? "已保存 · 第 " + report.revision + " 次修订"
                        : null}
            </div>
          </div>
          {draft ? (
            <div className="edit-actions">
              <button
                className="textbtn"
                disabled={busy}
                onClick={() => (dirty ? setDialog("discard") : finish())}
              >
                取消
              </button>
              <button
                className="primary"
                disabled={busy || !dirty || conflict}
                onClick={save}
              >
                保存修改
              </button>
            </div>
          ) : (
            editable && (
              <button className="secondary" onClick={() => begin()}>
                <PencilLine size={16} />
                编辑大纲
              </button>
            )
          )}
        </div>
        {!draft && <StartWriting report={report} />}
        <Notice text={error} />
        {conflict && (
          <a
            className="review-link"
            href={"/reports?report=" + report.id}
            target="_blank"
            rel="noopener noreferrer"
          >
            在新窗口查看最新大纲
          </a>
        )}
      </div>
      {chapters.map((chapter, i) => {
        const items = chapter.items;
        return (
          <article key={i}>
            <h3>
              <span>{number(i, -1)}</span>
              <Title
                label={number(i, -1) + "标题"}
                disabled={busy}
                value={chapter.title}
                edit={editable ? () => begin(i, -1) : undefined}
                change={draft ? (title) => update(i, { title }) : undefined}
                error={issue(chapter.title, titles)}
              />
            </h3>
            <ol>
              {items.map((value, j) => {
                const label = number(i, j);
                return (
                  <li
                    key={j}
                    className={
                      target?.chapter === i && target.item === j
                        ? "drop-target"
                        : ""
                    }
                    onDragOver={(event) => {
                      if (dragging.current?.chapter !== i) return;
                      event.preventDefault();
                      event.dataTransfer.dropEffect = "move";
                      if (target?.chapter !== i || target.item !== j)
                        setTarget({ chapter: i, item: j });
                    }}
                    onDrop={(event) => {
                      const from = dragging.current;
                      if (from?.chapter !== i) return;
                      event.preventDefault();
                      dragging.current = null;
                      setTarget(null);
                      move(i, from.item, j);
                    }}
                  >
                    {draft && (
                      <div
                        className="drag-grip"
                        title="拖动调整顺序"
                        aria-hidden="true"
                        draggable={!busy}
                        onDragStart={(event) => {
                          dragging.current = { chapter: i, item: j };
                          event.dataTransfer.setData(
                            "application/x-outline-item",
                            label,
                          );
                          event.dataTransfer.effectAllowed = "move";
                        }}
                        onDragEnd={() => {
                          dragging.current = null;
                          setTarget(null);
                        }}
                      >
                        <GripVertical size={16} />
                      </div>
                    )}
                    <span>{label}</span>
                    <Title
                      label={label + "标题"}
                      value={value}
                      disabled={busy}
                      error={issue(value, items)}
                      edit={editable ? () => begin(i, j) : undefined}
                      change={
                        draft
                          ? (text) =>
                              update(i, {
                                items: items.map((item, n) =>
                                  n === j ? text : item,
                                ),
                              })
                          : undefined
                      }
                    />
                    {draft && (
                      <div className="row-controls">
                        <button
                          title="上移"
                          aria-label={"上移小节" + label}
                          disabled={busy || j === 0}
                          onClick={() => move(i, j, j - 1)}
                        >
                          <ArrowUp size={16} />
                        </button>
                        <button
                          title="下移"
                          aria-label={"下移小节" + label}
                          disabled={busy || j === items.length - 1}
                          onClick={() => move(i, j, j + 1)}
                        >
                          <ArrowDown size={16} />
                        </button>
                        <button
                          title={
                            items.length === 1 ? "每章至少保留一个小节" : "删除"
                          }
                          aria-label={"删除小节" + label}
                          disabled={busy || items.length === 1}
                          onClick={() => setDialog({ chapter: i, item: j })}
                        >
                          <Trash2 size={15} />
                        </button>
                      </div>
                    )}
                  </li>
                );
              })}
            </ol>
            {draft && (
              <button
                className="add-section"
                disabled={busy || items.length >= 20}
                aria-label={number(i, -1) + "添加小节"}
                onClick={() => {
                  update(i, { items: [...items, ""] });
                  focus(i, items.length);
                }}
              >
                <Plus size={16} />
                {items.length === 20 ? "已达 20 节" : "添加小节"}
              </button>
            )}
          </article>
        );
      })}
      {dialog !== null && (
        <Modal
          title={
            dialog === "discard"
              ? "放弃本次修改？"
              : "删除小节 " + number(dialog.chapter, dialog.item) + "？"
          }
          onClose={() => setDialog(null)}
        >
          <p className="description">
            {dialog === "discard"
              ? "未保存的修改将丢失。"
              : chapters[dialog.chapter].items[dialog.item] || "空白标题"}
          </p>
          <div className="actions">
            <button
              className="secondary"
              disabled={busy}
              onClick={() => setDialog(null)}
            >
              继续编辑
            </button>
            <button
              className="primary"
              disabled={busy}
              onClick={() => {
                if (dialog === "discard") void discard();
                else {
                  remove(dialog.chapter, dialog.item);
                  setDialog(null);
                }
              }}
            >
              {dialog === "discard" ? "放弃修改" : "确认删除"}
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
