"use client";
import { useState, useEffect, useRef } from "react";
import { ChevronDown, LogOut } from "lucide-react";
import { z } from "zod";
import { api, bindView, message, User } from "@/lib/api";
import { Notice } from "./common";
import { RoleContext, RoleName, roleText } from "@/lib/roles";
import { Desk } from "./desk";
export function Workspace({ children }: { children: React.ReactNode }) {
  const authChannel = useRef<BroadcastChannel | null>(null);
  const [role, setRole] = useState<RoleName>("researcher");
  const [user, setUser] = useState(""),
    [error, setError] = useState(""),
    [all, setAll] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true,
      view = "";
    async function refresh() {
      try {
        const u = await api("/auth/me", User);
        if (!active) return;
        if (view && view !== u.view) {
          location.replace("/reports");
          return;
        }
        view = u.view;
        bindView(view);
        setRole(u.role);
        setUser(u.name);
        setError("");
        setAll(location.search === "?all");
      } catch (e) {
        if (active) setError(message(e));
      }
    }
    function hide() {
      document.body.style.visibility = "hidden";
    }
    function show(e: PageTransitionEvent) {
      if (e.persisted) location.reload();
    }
    function focus() {
      if (!document.hidden) void refresh();
    }
    const channel = new BroadcastChannel("h2-auth");
    authChannel.current = channel;
    channel.onmessage = () => location.reload();
    window.addEventListener("pagehide", hide);
    window.addEventListener("pageshow", show);
    document.addEventListener("visibilitychange", focus);
    void refresh();
    return () => {
      active = false;
      authChannel.current = null;
      channel.close();
      window.removeEventListener("pagehide", hide);
      window.removeEventListener("pageshow", show);
      document.removeEventListener("visibilitychange", focus);
    };
  }, []);
  async function logout() {
    setBusy(true);
    try {
      await api("/auth/logout", z.object({ ok: z.boolean() }), {});
      authChannel.current?.postMessage("logout");
      location.replace("/login");
    } catch (e) {
      setError(message(e));
      setBusy(false);
    }
  }
  if (!user)
    return (
      <main className="center">
        {error ? (
          <>
            <Notice text={error} />
            <button className="primary" onClick={() => location.reload()}>
              重新连接
            </button>
          </>
        ) : (
          "正在核对登录状态…"
        )}
      </main>
    );
  return (
    <RoleContext.Provider value={role}>
      <Desk
        all={all}
        account={
          <details
            className="account"
            onKeyDown={(e) => {
              if (e.key === "Escape") e.currentTarget.open = false;
            }}
            onBlur={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget))
                e.currentTarget.open = false;
            }}
          >
            <summary>
              <span className="avatar">{user[0]}</span>
              <span>{user}</span>
              <ChevronDown size={16} />
            </summary>
            <div className="accountMenu">
              <small>{roleText[role]}</small>
              <button disabled={busy} onClick={logout}>
                <LogOut size={17} />
                退出登录
              </button>
            </div>
          </details>
        }
      >
        <Notice text={error} />
        {children}
      </Desk>
    </RoleContext.Provider>
  );
}
