// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, it, expect, vi } from "vitest";
import { WritingConfirm, StartWriting } from "@/components/writing-confirm";
import { Detail } from "@/lib/api";
import { Chapter, sendGeneration } from "@/lib/writing";

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const report = Detail.parse({
  id: "a".repeat(32),
  created: "",
  name: "报告",
  description: "禁止回传原始需求",
  workspace_hub: true,
  revision: 2,
  mode: "real",
  status: "ready",
  error: null,
  result: {
    info: {
      name: "项目",
      location: "宁夏",
      client: "待补充",
      scale: "待补充",
      technology: "待补充",
    },
    chapters: Array.from({ length: 9 }, (_, i) => ({
      title: "章节" + i,
      items: ["修订要点"],
    })),
  },
});
const chapter = Chapter.parse({
  n: 4,
  title: "建设方案",
  version: 2,
  attempt: 1,
  state: "done",
  accepted: true,
  edited: true,
  error: null,
  paragraphs: ["不要发送正文"],
});

it("取消再打开时需重新授权，原始输入不属于正文发送范围", () => {
  const call = vi.fn();
  vi.stubGlobal("fetch", call);
  render(<StartWriting report={report} />);
  const start = screen.getByRole("button", { name: /确认大纲并生成全文/ });
  fireEvent.click(start);
  expect(screen.getByText(/最多预留 1.80 元/)).toBeDefined();
  expect(screen.queryByText(report.description)).toBeNull();
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByText("取消"));
  fireEvent.click(start);
  fireEvent.click(screen.getByText("确认生成"));
  expect(call).not.toHaveBeenCalled();
});
it("重写只预留单章费用，必须主动勾选", () => {
  const submit = vi.fn();
  render(
    <WritingConfirm
      report={report}
      action={{ kind: "retry", chapter }}
      busy={false}
      cancel={vi.fn()}
      submit={submit}
    />,
  );
  expect(screen.getByText(/最多预留 0.20 元/)).toBeDefined();
  const button = screen.getByText("确认生成");
  fireEvent.click(button);
  expect(submit).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(button);
  expect(submit).toHaveBeenCalledOnce();
});
it("请求只携带本批授权和版本，演示不携带付费同意", async () => {
  const calls: [string, object][] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    calls.push([url, JSON.parse(String(init.body))]);
    return Response.json({
      confirmed: null,
      state: "unconfirmed",
      completed: 0,
      failed: 0,
      adopted: 0,
      rate: null,
      chapters: [],
    });
  });
  await sendGeneration(report, { kind: "retry", chapter });
  await sendGeneration(report, { kind: "resume", count: 3 });
  await sendGeneration(
    { ...report, mode: "demo", workspace_hub: false },
    { kind: "start" },
  );
  const base = "/api/v1/reports/" + report.id + "/chapters";
  const approval = {
    revision: 2,
    consent: true,
    authorized_hub_chapters: true,
    allow_cross_border: true,
  };
  expect(calls).toEqual([
    [
      base + "/4/retry",
      { ...approval, expected_count: 1, attempt: 1, version: 2, rewrite: true },
    ],
    [base + "/resume", { ...approval, expected_count: 3 }],
    [base + "/confirm", { revision: 2, expected_count: 9, confirmed: true }],
  ]);
});
