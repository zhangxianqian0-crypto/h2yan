import { z } from "zod";
import { Role } from "./roles";
export const User = z.object({
  role: Role.default("researcher"),
  name: z.string(),
  view: z.string(),
});
export const Draft = z.object({
  source_ids: z.string().array().optional(),
  description: z.string(),
  sample: z.number().int().nullable(),
  request_id: z.string(),
});
export const Config = z.object({
  internal_text: z.boolean().optional(),
  verification: z.boolean().default(false),
  workspace_hub: z.boolean().default(false),
  real_available: z.boolean(),
  aihubmix_available: z.boolean(),
});
export const Summary = z.object({
  writing: z.string().nullable().optional(),
  outline_locked: z.boolean().optional(),
  id: z.string().regex(/^[a-f0-9]{32}$/),
  created: z.string(),
  description: z.string(),
  name: z.string(),
  mode: z.enum(["demo", "real", "aihubmix"]),
  status: z.enum(["draft", "ready", "running", "failed"]),
});
export const Detail = Summary.extend({
  internal_text: z.boolean().optional(),
  workspace_hub: z.boolean().optional(),
  source_ids: z.string().array().optional(),
  local_outline: z.boolean().optional(),
  revision: z.number().int().nonnegative().optional(),
  error: z.string().nullable(),
  result: z
    .object({
      info: z.object({
        name: z.string(),
        client: z.string(),
        location: z.string(),
        scale: z.string(),
        technology: z.string(),
      }),
      chapters: z
        .array(
          z.object({
            title: z.string().min(1),
            items: z.array(z.string().min(1)).min(1).max(20),
          }),
        )
        .length(9),
    })
    .nullable(),
})
  .refine((d) => (d.status === "ready") === !!d.result)
  .refine(
    (d) =>
      !d.result ||
      (d.revision ?? 0) > 0 ||
      d.result.chapters.every(
        (ch) => ch.items.length >= 3 && ch.items.length <= 5,
      ),
  );
export type Report = z.infer<typeof Detail>;
export type Project = z.infer<typeof Summary>;
export function canEditOutline(item: Project) {
  return (
    item.status === "ready" && !item.outline_locked && item.mode !== "aihubmix"
  );
}
export type Input = z.infer<typeof Draft>;
export const modes = {
  demo: "示例报告",
  real: "正式报告",
  aihubmix: "示例报告",
};
export const statuses = {
  draft: ["待生成大纲", "继续填写"],
  running: ["大纲生成中", "查看进度"],
  ready: ["大纲已生成", "查看大纲"],
  failed: ["生成失败", "查看原因"],
};
export class ApiError extends Error {
  constructor(
    message: string,
    public status = 0,
  ) {
    super(message);
  }
}
const Failure = z.object({
  error: z.object({ code: z.string(), message: z.string() }),
});
let view = "";
export function bindView(id: string) {
  view = id;
}
export function message(error: unknown) {
  return error instanceof ApiError
    ? error.message
    : "连接中断，请检查网络后重试。";
}
async function request(path: string, init: RequestInit) {
  const res = await fetch("/api/v1" + path, {
    cache: "no-store",
    ...init,
    headers: {
      "Content-Type": "application/json",
      "X-Workspace-View": view,
      ...init.headers,
    },
  });
  if (res.status === 401 && path !== "/auth/login") {
    window.location.replace(
      "/login?expired=1&return=" +
        encodeURIComponent(
          location.pathname +
            (/^\?report=[a-f0-9]{32}(?:&edit=1)?$/.test(location.search)
              ? location.search
              : ""),
        ),
    );
    throw new ApiError("登录已失效，请重新登录。", 401);
  }
  if (!res.ok) {
    const parsed = Failure.safeParse(await res.json().catch(() => null));
    throw new ApiError(
      parsed.success ? parsed.data.error.message : "服务暂不可用，请稍后重试。",
      res.status,
    );
  }
  return res;
}
export async function api<T>(
  path: string,
  schema: z.ZodType<T>,
  data?: unknown,
  key?: string,
) {
  const res = await request(path, {
    method:
      data === undefined
        ? "GET"
        : path === "/draft" ||
            path.endsWith("/requirements") ||
            path.endsWith("/sources") ||
            path.endsWith("/role") ||
            /\/chapters\/[1-9]$/.test(path)
          ? "PUT"
          : "POST",
    body: JSON.stringify(data),
    signal: AbortSignal.timeout(15000),
    headers: key ? { "Idempotency-Key": key } : {},
  });
  const parsed = schema.safeParse(await res.json());
  if (!parsed.success) throw new ApiError("报告数据已变化，请刷新后重试。");
  return parsed.data;
}
export async function consume(
  stream: ReadableStream<Uint8Array>,
  update: (text: string) => void,
) {
  const reader = stream.getReader(),
    decoder = new TextDecoder();
  let buffer = "",
    output = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) throw new ApiError("连接中断，正在核对进度。");
      buffer += decoder.decode(value, { stream: true });
      const events = buffer.split(/\r?\n\r?\n/);
      buffer = events.pop() ?? "";
      for (const event of events) {
        const type = event.match(/^event: *(.+)$/m)?.[1];
        const payload = JSON.parse(
          event.match(/^data: *(.+)$/m)?.[1] ?? "null",
        );
        if (type === "done") {
          const result = Detail.parse(payload);
          if (result.status !== "ready")
            throw new ApiError("任务尚未完成，请核对进度。");
          return result;
        }
        if (type === "error")
          throw new ApiError(Failure.parse(payload).error.message, 400);
        if (type === "chunk") {
          const piece = z
            .object({ reset: z.boolean().optional(), text: z.string() })
            .parse(payload);
          output = (piece.reset ? "" : output) + piece.text;
          update(output);
        }
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}
export async function generate(
  report: Report,
  signal: AbortSignal,
  update: (s: string) => void,
  workspaceHub: boolean,
) {
  const response = await request("/reports/" + report.id + "/generate", {
    method: "POST",
    signal: AbortSignal.any([signal, AbortSignal.timeout(75000)]),
    body: JSON.stringify({
      expected_description: report.description,
      ...(report.source_ids?.length
        ? { local_sources: report.source_ids }
        : {}),
      consent: report.mode !== "demo",
      allow_cross_border: workspaceHub || report.mode === "aihubmix",
      ...(workspaceHub ? { authorized_hub_text: true } : {}),
    }),
  });
  if (!response.body) throw new ApiError("没有收到大纲，请查看进度。");
  return consume(response.body, update);
}

export function uploadFile(
  file: File,
  progress: (value: number) => void,
  target?: { id: string; revision: number },
): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const req = new XMLHttpRequest();
    req.open(
      "POST",
      "/api/v1/library" + (target ? "/" + target.id + "/replace" : ""),
    );
    req.timeout = 120000;
    req.ontimeout = () => reject(new Error("上传超时，请刷新后核对结果。"));
    if (target) {
      req.setRequestHeader("X-Revision", String(target.revision));
      req.setRequestHeader("X-Confirmed", "true");
    }
    req.setRequestHeader("X-Workspace-View", view);
    req.setRequestHeader("X-Filename", encodeURIComponent(file.name));
    req.setRequestHeader("Content-Type", "application/octet-stream");
    req.responseType = "json";
    req.upload.onprogress = (e) =>
      progress(Math.round((e.loaded * 100) / file.size));
    req.onload = () => {
      if (req.status === 202) resolve(req.response);
      else if (req.status === 401) {
        location.replace("/login");
        reject(new Error("请重新登录。"));
      } else
        reject(
          new Error(
            Failure.safeParse(req.response).data?.error.message ??
              "上传未完成，请检查文件。",
          ),
        );
    };
    req.onerror = () => reject(new Error("连接中断，请刷新核对。"));
    req.send(file);
  });
}
export function reportUrl(item: Project) {
  return item.outline_locked
    ? "/reports/" + item.id + "/write"
    : "/reports?report=" + item.id;
}
export async function downloadWord(path: string, filename: string) {
  const res = await request(path, { signal: AbortSignal.timeout(30000) });
  if (
    !res.headers
      .get("content-type")
      ?.startsWith(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      )
  )
    throw new ApiError("文件格式异常，请重新导出。");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await res.blob());
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}
