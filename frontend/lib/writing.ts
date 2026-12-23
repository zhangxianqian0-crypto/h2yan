import { z } from "zod";
import { api, Report } from "./api";
const version = z.number().int().nonnegative();
const paragraphs = z.array(z.string().min(1)).max(20);
export const Version = z.object({
  version,
  created: z.string(),
  edited: z.boolean(),
  paragraphs,
});
export const Chapter = z.object({
  n: z.number().int().min(1).max(9),
  title: z.string(),
  version,
  attempt: version,
  state: z.enum(["queued", "running", "done", "failed"]),
  accepted: z.boolean(),
  edited: z.boolean(),
  error: z.string().nullable(),
  paragraphs,
});
export const Progress = z
  .object({
    confirmed: z.string().nullable(),
    state: z.enum(["unconfirmed", "generating", "complete"]),
    completed: version.max(9),
    failed: version.max(9),
    adopted: version.max(9),
    rate: z.number().nullable(),
    chapters: Chapter.array(),
  })
  .refine((p) =>
    p.confirmed
      ? p.chapters.length === 9 && p.chapters.every((c, i) => c.n === i + 1)
      : p.chapters.length === 0,
  );
export type ProgressData = z.infer<typeof Progress>;
export type ChapterData = z.infer<typeof Chapter>;
export const FileRecord = z.object({
  id: z.string().regex(/^[a-f0-9]{32}$/),
  created: z.string(),
  filename: z.string(),
  characters: version,
  versions: version.array().length(9),
});
export const FullText = z.object({
  linked: z.boolean().default(false),
  report_title: z.string(),
  label: z.string(),
  characters: version,
  info: z.object({ name: z.string() }),
  chapters: z
    .object({
      n: version,
      title: z.string(),
      version,
      references: z.record(z.string(), z.string()).optional(),
      items: z.string().array().min(1),
      paragraphs,
    })
    .refine((c) => c.items.length === c.paragraphs.length)
    .array()
    .length(9),
});
export type Generation =
  | { kind: "start" }
  | { kind: "resume"; count: number }
  | { kind: "retry"; chapter: ChapterData };
export function scope(action: Generation) {
  return action.kind === "start"
    ? 9
    : action.kind === "resume"
      ? action.count
      : 1;
}
export function sendGeneration(report: Report, action: Generation) {
  const count = scope(action);
  const path = "/reports/" + report.id + "/chapters";
  const consent = report.internal_text
    ? { consent: true }
    : report.source_ids?.length
      ? { local_sources: report.source_ids, consent: true }
      : report.mode === "demo"
        ? {}
        : {
            consent: true,
            allow_cross_border: true,
            authorized_hub_chapters: true,
          };
  const common = {
    ...consent,
    expected_count: count,
    revision: report.revision ?? 0,
  };
  if (action.kind === "start")
    return api(path + "/confirm", Progress, { ...common, confirmed: true });
  if (action.kind === "resume") return api(path + "/resume", Progress, common);
  const c = action.chapter;
  return api(path + "/" + c.n + "/retry", Progress, {
    ...common,
    attempt: c.attempt,
    version: c.version,
    rewrite: c.version > 0,
  });
}
export const cn = (n: number) => "第" + "一二三四五六七八九"[n - 1] + "章";
export const stateNames = {
  queued: "等待中",
  running: "生成中",
  done: "已生成",
  failed: "未完成",
};
