"use client";
import Outline from "@/components/outline";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  Plus,
  LayoutGrid,
  List,
  ChevronDown,
  FolderOpen,
} from "lucide-react";
import { z } from "zod";
import {
  api,
  canEditOutline,
  Draft,
  Input,
  message,
  Project,
  statuses,
  reportUrl,
} from "@/lib/api";
import { useReports, displayName } from "@/components/desk";
import { Notice } from "@/components/common";

function reportStage(item: Project) {
  if (!item.writing) return item.status;
  if (item.writing === "已优化") return "optimized";
  if (item.writing === "内容已生成" || item.writing === "正文完成")
    return "complete";
  return "writing";
}

function ReportCard({ item }: { item: Project }) {
  const [status, action] = item.writing
    ? [item.writing, "查看正文"]
    : statuses[item.status];
  const name = displayName(item);
  const viewUrl = reportUrl(item);
  const edit = canEditOutline(item);
  return (
    <div className="report" data-stage={reportStage(item)}>
      <a className="doc-name" href={viewUrl}>
        <span className="paper">
          <svg width="26" height="30" viewBox="0 0 26 30" aria-hidden="true">
            <path
              fill="currentColor"
              d="M2 3Q2 0 5 0H16L24 8V27Q24 30 21 30H5Q2 30 2 27Z"
            />
            <path fill="white" fillOpacity=".46" d="M16 0L24 8H16Z" />
            <path stroke="white" strokeWidth="2" d="M7 14H19M7 20H16" />
          </svg>
        </span>

        <span className="file-label" title={name}>
          {name}
        </span>
      </a>
      <span className={"state " + item.status}>{status}</span>

      <time>{item.created.slice(0, 16).replaceAll("-", ".")}</time>
      <div className="row-actions">
        <a
          className={edit ? "report-action edit-link" : "report-action"}
          href={edit ? viewUrl + "&edit=1" : viewUrl}
        >
          {edit ? "编辑大纲" : action}
        </a>
      </div>
    </div>
  );
}
function ReportList({ all, active }: { all: boolean; active?: string }) {
  const { items, loading, error, more } = useReports();
  const [limit, setLimit] = useState(12);
  const [status, setStatus] = useState("all");
  const [grid, setGrid] = useState(false);
  const source = all
    ? items
    : items.filter((item) => item.id !== active).slice(0, 6);
  if (active && !source.length && !error) return null;
  const filtered =
    status === "all"
      ? source
      : source.filter((item) => reportStage(item) === status);
  return (
    <section className="recent">
      <div className="list-top">
        <h2>{all ? "全部报告" : active ? "其他最近报告" : "最近报告"}</h2>
        {!loading && !error && (
          <span className="report-count" aria-live="polite">
            {all && more ? (
              "正在统计…"
            ) : (
              <>
                共 <strong>{filtered.length}</strong> 条数据
              </>
            )}
          </span>
        )}
        {all && (
          <a href="/reports#project-input" className="primary handheld">
            <Plus size={16} />
            新建报告
          </a>
        )}
        {!all && items.length > 0 && (
          <a className="see-all" href="/reports?all">
            查看全部
          </a>
        )}
      </div>
      {source.length > 0 && (
        <div className="view-tools">
          <label className="filter">
            <select
              aria-label={all ? "按状态筛选全部报告" : "按状态筛选最近报告"}
              value={status}
              onChange={(e) => {
                setStatus(e.target.value);
                setLimit(12);
              }}
            >
              <option value="all">全部状态</option>
              <option value="writing">内容生成中</option>
              <option value="complete">内容已生成</option>
              <option value="optimized">已优化</option>
              {Object.entries(statuses).map(([value, [label]]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
            <ChevronDown size={15} />
          </label>
          <div className="switcher">
            <button
              aria-label="列表视图"
              aria-pressed={!grid}
              onClick={() => setGrid(false)}
            >
              <List size={18} />
            </button>
            <button
              aria-label="卡片视图"
              aria-pressed={grid}
              onClick={() => setGrid(true)}
            >
              <LayoutGrid size={17} />
            </button>
          </div>
        </div>
      )}
      {filtered.length > 0 ? (
        <div className={grid ? "cards" : "rows"}>
          {!grid && (
            <div className="fields">
              <span>报告名称</span>
              <span>状态</span>

              <span>创建时间</span>
              <span>操作</span>
            </div>
          )}
          {filtered.slice(0, limit).map((item) => (
            <ReportCard item={item} key={item.id} />
          ))}
        </div>
      ) : (
        !error && (
          <div className="blank">
            {loading || (all && more) ? (
              "正在读取报告…"
            ) : source.length ? (
              <>
                <span>没有符合当前状态的报告</span>
                <button onClick={() => setStatus("all")}>清除筛选</button>
              </>
            ) : (
              <>
                <FolderOpen size={30} strokeWidth={1.45} />
                <strong>还没有报告</strong>
                {all ? (
                  <a href="/reports#project-input">
                    创建第一份报告 <ArrowRight size={16} />
                  </a>
                ) : (
                  <span>点击“存入我的报告”后，可在这里继续编辑。</span>
                )}
              </>
            )}
          </div>
        )
      )}
      {error && (
        <div className="between">
          <Notice text={error} />
          <button onClick={() => location.reload()}>重新加载</button>
        </div>
      )}
      {all && filtered.length > limit && (
        <button className="secondary more" onClick={() => setLimit(limit + 12)}>
          加载更多
        </button>
      )}
    </section>
  );
}
export default function Home() {
  const { items, loading } = useReports();
  const [data, setData] = useState<{ draft: Input; samples: string[] } | null>(
    null,
  );
  const [selected, select] = useState<{
    id: string;
    startEditing?: boolean;
  }>();
  const [createdId, setCreatedId] = useState<string>();
  const [all, setAll] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (location.search === "?all") {
      queueMicrotask(() => setAll(true));
      return;
    }
    const params = new URLSearchParams(location.search);
    const id = params.get("report");
    if (id) {
      queueMicrotask(() =>
        select({ id, startEditing: params.get("edit") === "1" }),
      );
      return;
    }
    Promise.all([api("/draft", Draft), api("/samples", z.array(z.string()))])
      .then(([draft, samples]) => setData({ draft, samples }))
      .catch((e) => setError(message(e)));
  }, []);
  useEffect(() => {
    if (data && location.hash === "#project-input")
      document.getElementById("project-input")?.focus();
  }, [data]);
  return (
    <main className={all ? "library" : "home"}>
      <div className="wrap">
        {!all &&
          (selected ? (
            <Outline key={selected.id} {...selected} inline />
          ) : data ? (
            <Outline
              inline
              fresh={data}
              onCreated={setCreatedId}
              first={!loading && !items.length}
            />
          ) : error ? (
            <div className="between">
              <Notice text={error} />
              <button onClick={() => location.reload()}>重新加载</button>
            </div>
          ) : (
            <p className="muted">正在读取草稿…</p>
          ))}
        <ReportList all={all} active={selected?.id ?? createdId} />
      </div>
    </main>
  );
}
