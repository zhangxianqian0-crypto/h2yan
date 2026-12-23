import { useState } from "react";
import { api, message, Project } from "./lib/api";
import { z } from "zod";
export async function cloudRequest(path: string, init: RequestInit) {
  const headers = new Headers(init.headers);
  const req = {
    op: "request",
    method: init.method || "GET",
    path,
    view: headers.get("x-workspace-view") || "",
    key: headers.get("idempotency-key") || "",
    data: init.body ? JSON.parse(String(init.body)) : null,
  };
  async function call(body: unknown, signal?: AbortSignal | null) {
    return fetch(location.pathname, {
      method: "POST",
      cache: "no-store",
      redirect: "error",
      signal,
      headers: { "Content-Type": "application/json", "X-H2-Workspace": "1" },
      body: JSON.stringify(body),
    });
  }
  let r = await call(req, init.signal);
  if (r.status === 202 && path.endsWith("/exports")) {
    const { ticket } = await r.json();
    const signal = AbortSignal.timeout(180000);
    for (let i = 0; i < 80; i++) {
      await new Promise((done) => setTimeout(done, 2000));
      r = await call(
        { ...req, path: path + "/check/" + ticket, data: null, method: "GET" },
        signal,
      );
      if (r.status !== 202) break;
    }
  }
  if (r.ok && /\/exports\/[a-f0-9]{32}$/.test(path)) {
    const { content } = await r.json();
    return new Response(
      Uint8Array.from(atob(content), (s) => s.charCodeAt(0)),
      {
        headers: {
          "content-type":
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        },
      },
    );
  }
  return r;
}
export function Remove({ item }: { item: Project }) {
  const [busy, setBusy] = useState(false);
  return (
    <button
      className="remove-report"
      disabled={busy}
      aria-label={"删除报告 " + item.name}
      onClick={async () => {
        if (
          !confirm(
            "确认永久删除“" +
              item.name +
              "”及其大纲、正文、历史版本和全部云端 Word？删除后无法恢复。",
          )
        )
          return;
        setBusy(true);
        try {
          await api(
            "/reports/" + item.id + "/remove",
            z.object({ ok: z.boolean() }),
            { confirmed: true, revision: item.sequence },
          );
          window.dispatchEvent(new Event("reports-changed"));
          location.reload();
        } catch (e) {
          alert(message(e));
          setBusy(false);
        }
      }}
    >
      删除
    </button>
  );
}
