"use client";
import { INTERNAL_TEXT } from "@/lib/internal";
import { useState, useEffect } from "react";
import { ArrowRight } from "lucide-react";
import { api, message, User } from "@/lib/api";
import { Brand, Notice } from "@/components/common";

export default function Login() {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    if (location.search.includes("expired")) {
      document.title = "请登录 · 氢研 · 氢能可研报告工作台";
      const notice = document.querySelector<HTMLElement>("#expired");
      if (notice) notice.hidden = false;
    }
  }, []);
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const code = String(new FormData(e.currentTarget).get("code")).trim();
    if (!code) {
      setError("请输入个人邀请码。");
      return;
    }
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await api("/auth/login", User, {
        code,
        ...(INTERNAL_TEXT ? { internal_consent: true } : {}),
      });
      new BroadcastChannel("h2-auth").postMessage("login");
      const path = new URLSearchParams(location.search).get("return") ?? "";
      location.replace(
        /^\/reports(?:\/[a-f0-9]{32}\/(?:outline|write|preview)|\?report=[a-f0-9]{32}(?:&edit=1)?)$/.test(
          path,
        ) ||
          path === "/members" ||
          path === "/library"
          ? path
          : "/reports",
      );
    } catch (err) {
      setError(message(err));
      setBusy(false);
    }
  }
  return (
    <main className="login">
      <div className="access">
        <div className="access-art">
          <Brand />
        </div>
        <form className="loginform" onSubmit={submit}>
          <h1>登录工作台</h1>
          <p className="muted">
            {process.env.NEXT_PUBLIC_CLOUD_WORKSPACE === "1"
              ? "草稿、报告和 Word 文件保存在腾讯云上海，直至你删除。项目文字由团队设备处理。"
              : INTERNAL_TEXT
                ? "草稿和报告仅保存在这台设备上，项目文字也在此处理。"
                : "使用个人邀请码，继续你的氢能可研项目。"}
          </p>
          <p id="expired" className="muted" hidden>
            登录已过期，请重新登录。
          </p>
          <label htmlFor="code">个人邀请码</label>
          <input
            id="code"
            type="password"
            name="code"
            placeholder="请输入邀请码"
            autoComplete="off"
            maxLength={160}
            required
          />
          {INTERNAL_TEXT && (
            <label className="internal-consent">
              <input required type="checkbox" name="consent" />
              我只填写公开或已获授权并脱敏的内容
            </label>
          )}
          <Notice text={error} />
          <button className="primary" disabled={busy}>
            {busy ? "正在登录…" : "进入工作台"}
            <ArrowRight size={19} />
          </button>
        </form>
      </div>
    </main>
  );
}
