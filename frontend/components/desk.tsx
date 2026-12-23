"use client";
import { INTERNAL_TEXT } from "@/lib/internal";
import { createContext, useContext, useEffect, useState, useRef } from "react";
import { usePathname } from "next/navigation";
import {
  Users,
  FileText,
  BookOpen,
  FolderClosed,
  LayoutDashboard,
  Menu,
  PanelLeft,
  Plus,
  Search,
  X,
  ArrowUpRight,
} from "lucide-react";
import { api, Summary, Project, message, statuses, reportUrl } from "@/lib/api";
import { RoleContext } from "@/lib/roles";
import { Brand, Modal, Notice } from "./common";

type Index = {
  items: Project[];
  loading: boolean;
  error: string;
  more: boolean;
};
const initial: Index = { items: [], loading: true, error: "", more: false };
const Reports = createContext(initial);
export const useReports = () => useContext(Reports);
const url = reportUrl;
export function displayName(item: Project) {
  const name =
    item.name === "未命名报告"
      ? item.description
          .replace(/^项目名称[：:]\s*/, "")
          .split(/[\n，。；]/)[0]
          ?.slice(0, 38) || item.name
      : item.name;
  return item.mode === "real" ? name : "样例 · " + name;
}
function SearchReports({ close }: { close: () => void }) {
  const { items, error, loading, more } = useReports();
  const [query, setQuery] = useState("");
  const found = items.filter((item) =>
    (item.name + " " + item.description)
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  return (
    <Modal title="搜索报告" onClose={close}>
      <div className="lookup">
        <Search size={18} />
        <input
          type="search"
          onKeyDown={(e) => {
            if (e.key === "Escape" && !e.nativeEvent.isComposing) {
              e.preventDefault();
              close();
            }
          }}
          aria-label="搜索报告"
          placeholder="输入报告名称或项目关键词"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>
      <div className="matches">
        {found.map((item) => (
          <a key={item.id} href={url(item)}>
            <FileText size={17} />
            <span>{displayName(item)}</span>
            <small>{item.writing || statuses[item.status][0]}</small>
          </a>
        ))}
      </div>
      <Notice text={error} />
      {loading || more ? (
        <p>正在检索…</p>
      ) : (
        !error &&
        !found.length && (
          <p>{query.trim() ? "未找到匹配的报告" : "还没有报告"}</p>
        )
      )}
    </Modal>
  );
}
export function Desk({
  children,
  account,
  all,
}: {
  children: React.ReactNode;
  account: React.ReactNode;
  all: boolean;
}) {
  const role = useContext(RoleContext);
  const path = usePathname();
  const home = path === "/reports" && !all;
  const [index, setIndex] = useState(initial);
  const [collapsed, setCollapsed] = useState(
      path.endsWith("/write") || path.endsWith("/preview"),
    ),
    [mobile, setMobile] = useState(false),
    [search, setSearch] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const drawer = useRef<HTMLDialogElement>(null);
  const full = all || search;
  useEffect(() => {
    let active = true;
    async function read() {
      const byId = new Map<string, Project>();
      try {
        let offset = 0;
        do {
          const page = await api(
            "/reports?limit=50&offset=" + offset,
            Summary.array(),
          );
          if (!active) return;
          for (const item of page) byId.set(item.id, item);
          const more = page.length === 50;
          setIndex({
            items: [...byId.values()],
            loading: false,
            more,
            error: "",
          });
          if (!more || !full) break;
          offset += page.length;
        } while (active);
      } catch (e) {
        if (active)
          setIndex((prev) => ({
            ...prev,
            loading: false,
            more: false,
            error: message(e),
          }));
      }
    }
    void read();
    return () => {
      active = false;
    };
  }, [full, refresh, path]);
  useEffect(() => {
    const update = () => setRefresh((n) => n + 1);
    window.addEventListener("reports-changed", update);
    return () => window.removeEventListener("reports-changed", update);
  }, []);
  const running = index.items.some(
    (item) => item.status === "running" || item.writing === "内容生成中",
  );
  useEffect(() => {
    if (!running || path !== "/reports") return;
    const interval = setInterval(() => {
      if (!document.hidden) setRefresh((n) => n + 1);
    }, 4500);
    return () => clearInterval(interval);
  }, [running, path]);
  useEffect(() => {
    function shortcut(e: KeyboardEvent) {
      if (
        (e.metaKey || e.ctrlKey) &&
        e.key.toLowerCase() === "k" &&
        !document.querySelector("dialog[open]")
      ) {
        e.preventDefault();
        setSearch(true);
      }
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);
  useEffect(() => {
    const el = drawer.current!;
    if (!mobile) {
      el.close();
      return;
    }
    const narrow = window.matchMedia("(max-width: 960px)");
    const syncDrawer = () => {
      if (!narrow.matches) setMobile(false);
    };
    el.showModal();
    syncDrawer();
    narrow.addEventListener("change", syncDrawer);
    return () => narrow.removeEventListener("change", syncDrawer);
  }, [mobile]);
  const sidebar = (
    <>
      <div className="railbrand">
        <a href="/reports">
          <Brand />
        </a>
        <button
          className="icon handheld"
          aria-label="关闭导航"
          onClick={() => setMobile(false)}
        >
          <X size={19} />
        </button>
      </div>
      <a
        className="add"
        href="/reports#project-input"
        onClick={(e) => {
          if (!home) return;
          const target = document.getElementById("project-input");
          if (
            target instanceof HTMLTextAreaElement &&
            target.dataset.scratch === "true"
          ) {
            e.preventDefault();
            setMobile(false);
            drawer.current?.close();
            if (target.value.trim()) {
              window.dispatchEvent(new Event("new-project"));
              return;
            }
            target.focus();
            target.scrollIntoView({ block: "center" });
          }
        }}
      >
        <Plus size={18} />
        新建报告
      </a>
      <nav aria-label="工作区">
        <a href="/reports" aria-current={home ? "page" : undefined}>
          <LayoutDashboard size={18} />
          工作台
        </a>
        <a href="/reports?all" aria-current={all ? "page" : undefined}>
          <FolderClosed size={18} />
          我的报告
        </a>
        {!INTERNAL_TEXT && (
          <a
            href="/library"
            aria-current={path === "/library" ? "page" : undefined}
          >
            <BookOpen size={18} />
            知识库
          </a>
        )}
        {role === "super" && (
          <a
            href="/members"
            aria-current={path === "/members" ? "page" : undefined}
          >
            <Users size={18} />
            团队管理
          </a>
        )}
      </nav>
      {index.items.length > 0 && (
        <section className="shortcuts">
          <h2>最近项目</h2>
          {index.items.slice(0, 6).map((item) => (
            <a
              href={url(item)}
              title={displayName(item)}
              key={item.id}
              aria-current={path === url(item) ? "page" : undefined}
            >
              <FileText size={16} />
              <span>{displayName(item)}</span>
              <ArrowUpRight size={14} />
            </a>
          ))}
        </section>
      )}
      <div className="rail-art" aria-hidden="true" />
    </>
  );
  return (
    <Reports.Provider value={index}>
      <div className={"desk" + (collapsed ? " folded" : "")}>
        <aside className="rail fixed-rail">{sidebar}</aside>
        <dialog
          className="rail drawer"
          ref={drawer}
          aria-label="导航"
          onCancel={() => setMobile(false)}
          onClick={(e) => {
            if (e.clientX > e.currentTarget.getBoundingClientRect().right)
              setMobile(false);
          }}
        >
          {mobile && sidebar}
        </dialog>
        <div className="stage">
          <header className="toolbar">
            <button
              className="icon wide"
              aria-label={collapsed ? "展开侧栏" : "收起侧栏"}
              aria-expanded={!collapsed}
              onClick={() => setCollapsed(!collapsed)}
            >
              <PanelLeft size={18} />
            </button>
            <button
              className="icon handheld"
              aria-label="打开导航"
              onClick={() => setMobile(true)}
            >
              <Menu size={20} />
            </button>
            <span className="place">
              {path === "/members"
                ? "团队管理"
                : path === "/library"
                  ? "知识库"
                  : all
                    ? "我的报告"
                    : home
                      ? "工作台"
                      : path === "/reports/new"
                        ? "创建报告"
                        : path.endsWith("/write")
                          ? "正文审阅"
                          : path.endsWith("/preview")
                            ? "全文预览"
                            : "报告大纲"}
            </span>
            <button
              className="find"
              aria-label="搜索报告"
              onClick={() => setSearch(true)}
            >
              <Search size={17} />
              <span>搜索报告</span>
              <kbd>⌘ K</kbd>
            </button>
            {account}
          </header>
          {children}
        </div>
        {search && <SearchReports close={() => setSearch(false)} />}
      </div>
    </Reports.Provider>
  );
}
