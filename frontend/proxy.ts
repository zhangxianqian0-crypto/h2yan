import { INTERNAL_TEXT } from "@/lib/internal";
import { NextRequest } from "next/server";

function fail(status: number, message: string) {
  return Response.json(
    { error: { code: "PROXY", message } },
    { status, headers: { "Cache-Control": "no-store" } },
  );
}
export async function proxy(req: NextRequest) {
  const upstream = process.env.WORKSPACE_API,
    secret = process.env.PROXY_SHARED_SECRET,
    origin = process.env.WORKSPACE_ORIGIN;
  if (!upstream || !secret || !origin) return fail(503, "工作台暂不可用，请联系管理员。");
  const url = new URL(origin);
  if (
    req.headers.get("host") !== url.host ||
    !["GET", "POST", "PUT"].includes(req.method) ||
    (req.method !== "GET" && req.headers.get("origin") !== origin) ||
    (req.headers.has("sec-fetch-site") &&
      req.headers.get("sec-fetch-site") !== "same-origin")
  )
    return fail(403, "请从工作台访问。");
  const path = req.nextUrl.pathname;
  if (!/^\/api\/v1\/[a-z0-9/-]+$/.test(path)) return fail(404, "地址无效。");
  // This stage listens only on loopback. Do not trust client-supplied forwarding headers.
  if (
    INTERNAL_TEXT &&
    (path.startsWith("/api/v1/library") || path.endsWith("/sources"))
  )
    return fail(403, "请直接填写项目描述，暂不支持上传附件。");
  const headers = new Headers({
    "x-proxy-secret": secret,
    "x-client-ip": "127.0.0.1",
    "x-forwarded-proto": url.protocol.slice(0, -1),
    "content-type": "application/json",
    "accept-encoding": "identity",
  });
  const session = req.cookies.get(
    INTERNAL_TEXT ? "h2_internal_session" : "h2_session",
  );
  if (session)
    headers.set("cookie", "h2_session=" + encodeURIComponent(session.value));
  for (const name of ["idempotency-key", "x-workspace-view"]) {
    const value = req.headers.get(name);
    if (value) headers.set(name, value);
  }
  try {
    const replace = /^\/api\/v1\/library\/[a-f0-9]{32}\/replace$/.test(path);
    const upload =
      req.method === "POST" && (path === "/api/v1/library" || replace);
    if (replace) {
      headers.set("x-revision", req.headers.get("x-revision") ?? "");
      headers.set("x-confirmed", req.headers.get("x-confirmed") ?? "");
    }
    if (upload) {
      const name = req.headers.get("x-filename");
      if (!name || name.length > 1800) return fail(422, "文件名无效。");
      headers.set("x-filename", name);
      headers.set("content-type", "application/octet-stream");
    }
    // Up to 189 titles of 160 Unicode characters, plus JSON structure.
    const maxBytes = upload
      ? 50 * 1024 * 1024
      : req.method === "POST" &&
          /^\/api\/v1\/reports\/[a-f0-9]{32}\/outline$/.test(path)
        ? 128 * 1024
        : req.method === "PUT" &&
            /^\/api\/v1\/reports\/[a-f0-9]{32}\/chapters\/[1-9]$/.test(path)
          ? 256 * 1024
          : 32768;
    if (Number(req.headers.get("content-length")) > maxBytes)
      return fail(413, "输入过长。");
    const body = req.method === "GET" ? undefined : await req.arrayBuffer();
    if (body && body.byteLength > maxBytes) return fail(413, "输入过长。");
    const result = await fetch(upstream + path + req.nextUrl.search, {
      method: req.method,
      headers,
      body,
      redirect: "error",
      cache: "no-store",
      signal: req.signal,
    });
    const out = new Headers({
      "Cache-Control": "no-store, no-transform",
      "X-Accel-Buffering": "no",
    });
    for (const key of ["content-type", "content-disposition", "retry-after"]) {
      const val = result.headers.get(key);
      if (val) out.set(key, val);
    }
    for (const cookie of result.headers.getSetCookie())
      out.append(
        "set-cookie",
        INTERNAL_TEXT
          ? cookie.replace(/^h2_session=/, "h2_internal_session=")
          : cookie,
      );
    return new Response(result.body, { status: result.status, headers: out });
  } catch {
    return fail(503, "工作台暂时无法连接，请稍后再试。");
  }
}
export const config = { matcher: "/api/:path*" };
