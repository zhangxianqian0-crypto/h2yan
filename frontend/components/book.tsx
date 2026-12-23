"use client";
import { Assistant, CopyButton, chapterText } from "./assistant";
import { useReferences } from "./library";
import { useEffect, useState, useRef } from "react";
import { Download, History } from "lucide-react";
import { z } from "zod";
import { api, downloadWord, message } from "@/lib/api";
import { FileRecord, FullText, cn } from "@/lib/writing";
import { Back, Modal, Notice } from "./common";

type RecordFile = z.infer<typeof FileRecord>;
export default function Book({ id }: { id: string }) {
  const path = "/reports/" + id;
  const [book, setBook] = useState<z.infer<typeof FullText>>(),
    [files, setFiles] = useState<RecordFile[]>([]);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<"export" | "history">();
  const lock = useRef(false);
  useEffect(() => {
    let active = true;
    api(path + "/fulltext", FullText)
      .then((b) => {
        if (active) setBook(b);
      })
      .catch((e) => {
        if (active) setError(message(e));
      });
    return () => {
      active = false;
    };
  }, [path]);
  async function run(fn: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
    } catch (e) {
      setDialog(undefined);
      setError(message(e) + " 请刷新页面或核对导出记录。");
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  async function download(f: RecordFile) {
    await downloadWord(path + "/exports/" + f.id, f.filename);
    setNotice("已请求下载，可从导出记录重新下载。");
  }
  const refs = useReferences(
    id,
    !!book?.chapters.some((ch) => Object.keys(ch.references ?? {}).length),
  );
  const versions = book?.chapters.map((c) => c.version);
  return (
    <main className="writer">
      {refs.modal}
      <div className="bookTop">
        <Back href={path + "/write"}>返回正文</Back>
        <div className="bookActions">
          <button
            className="textbtn"
            disabled={busy}
            onClick={() =>
              run(async () => {
                setFiles(await api(path + "/exports", FileRecord.array()));
                setDialog("history");
              })
            }
          >
            <History size={16} />
            导出记录
          </button>
          <button
            className="primary"
            disabled={busy || !book}
            onClick={() => setDialog("export")}
          >
            <Download size={16} />
            导出 Word
          </button>
        </div>
      </div>
      <Notice text={error} />
      {notice && (
        <p className="savedNote" role="status">
          {notice}
        </p>
      )}
      {book && (
        <div className="editorStrip">
          <CopyButton
            id={id}
            text={[
              book.report_title || book.info.name + "可行性研究报告",
              ...book.chapters.map(chapterText),
            ].join("\n\n")}
          />
          <Assistant
            id={id}
            linked={book.linked}
            versions={versions}
            onApply={() => location.reload()}
          />
        </div>
      )}
      {!book && !error && <p>正在读取全文…</p>}
      {book && (
        <div className="readingDesk">
          <aside className="catalog">
            <div className="report-side-content">
              <h2>全文目录</h2>
              <nav>
                {book.chapters.map((ch) => (
                  <a key={ch.n} href={"#chapter" + ch.n}>
                    <span>{String(ch.n).padStart(2, "0")}</span>
                    {ch.title}
                  </a>
                ))}
              </nav>
            </div>
          </aside>
          <div
            className="manuscript fullBook"
            role="region"
            aria-label="报告全文"
          >
            <h1>{book.report_title || book.info.name + "可行性研究报告"}</h1>
            <small>
              {book.label}　·　9 章　·　{book.characters} 字
            </small>
            {book.chapters.map((ch) => (
              <article key={ch.n} id={"chapter" + ch.n}>
                <h2>
                  {cn(ch.n)}　{ch.title}
                </h2>
                {ch.items.map((item, j) => (
                  <div className="passage" key={j}>
                    <h3>
                      {ch.n}.{j + 1}　{item}
                    </h3>
                    <p
                      data-version={ch.version}
                      data-n={ch.n}
                      data-section={j + 1}
                    >
                      {ch.paragraphs[j]}
                    </p>
                    {refs.link(ch.n, ch.version, j + 1)}
                  </div>
                ))}
              </article>
            ))}
          </div>
        </div>
      )}
      {dialog === "export" && book && (
        <Modal
          title="导出 Word 初稿"
          onClose={() => {
            if (!busy) setDialog(undefined);
          }}
        >
          <p className="description">
            将已保存的九章正文导出为可编辑的 Word 文档。
          </p>
          <div className="actions">
            <button
              disabled={busy}
              className="secondary"
              onClick={() => setDialog(undefined)}
            >
              取消
            </button>
            <button
              disabled={busy}
              className="primary"
              onClick={() =>
                run(async () => {
                  const f = await api(path + "/exports", FileRecord, {
                    confirmed: true,
                    versions,
                  });
                  setDialog(undefined);
                  await download(f);
                })
              }
            >
              {busy ? "正在导出…" : "确认导出"}
            </button>
          </div>
        </Modal>
      )}
      {dialog === "history" && (
        <Modal title="导出记录" onClose={() => setDialog(undefined)}>
          {!files.length && <p>暂无导出记录。</p>}
          {files.map((f) => (
            <div className="downloadRow" key={f.id}>
              <strong>{f.filename}</strong>
              <small>
                {f.created} ·{" "}
                {JSON.stringify(versions) === JSON.stringify(f.versions)
                  ? "当前版本"
                  : "历史版本"}
              </small>
              <button
                className="textbtn"
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    await download(f);
                    setDialog(undefined);
                  })
                }
              >
                <Download size={16} />
                重新下载
              </button>
            </div>
          ))}
        </Modal>
      )}
    </main>
  );
}
