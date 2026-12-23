// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { Detail, Report } from "@/lib/api";
import OutlineEditor from "@/components/outline-editor";

const chapters = Array.from({ length: 9 }, (_, i) => ({
  title: "标题" + i,
  items: ["背景", "依据", "方案"],
}));
const info = {
  name: "测试项目",
  client: "待补充",
  location: "待补充",
  scale: "待补充",
  technology: "待补充",
};
const report: Report = {
  id: "b".repeat(32),
  mode: "real",
  status: "ready",
  name: "测试",
  description: "本机验证",
  created: "2026-12-22",
  revision: 0,
  error: null,
  result: { info, chapters },
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
describe("研究员校对大纲", () => {
  it("模型初稿和手改版分别校验节数", () => {
    const manual = structuredClone(chapters);
    manual[0].items = ["研究范围"];
    manual[1].items = Array.from({ length: 20 }, (_, i) => String(i));
    const value = { ...report, result: { info, chapters: manual } };
    expect(Detail.safeParse(value).success).toBe(false);
    expect(Detail.safeParse({ ...value, revision: 1 }).success).toBe(true);
    manual[1].items.push("过多");
    expect(Detail.safeParse({ ...value, revision: 1 }).success).toBe(false);
  });
  it("只提交报告版本和九章，重试沿用同一保存标识", async () => {
    vi.stubGlobal("requestAnimationFrame", () => 0);
    const saved = vi.fn();
    const send = vi
      .fn()
      .mockRejectedValueOnce(new Error())
      .mockImplementation(async (_url, options) => {
        const data = JSON.parse(options.body);
        return Response.json({
          ...report,
          revision: 1,
          result: { info, chapters: data.chapters },
        });
      });
    vi.stubGlobal("fetch", send);
    render(<OutlineEditor report={report} onSaved={saved} />);
    fireEvent.click(screen.getByText("标题0"));
    fireEvent.change(screen.getByLabelText("第一章标题"), {
      target: { value: " 调整范围 " },
    });
    fireEvent.click(screen.getByText("保存修改"));
    await screen.findByRole("alert");
    expect(
      (screen.getByLabelText("第一章标题") as HTMLTextAreaElement).value,
    ).toBe(" 调整范围 ");
    fireEvent.click(screen.getByText("保存修改"));
    await waitFor(() => expect(saved).toHaveBeenCalledOnce());
    expect(send).toHaveBeenCalledTimes(2);
    const key = send.mock.calls[0][1].headers["Idempotency-Key"];
    expect(key).toBeTruthy();
    for (const [url, opts] of send.mock.calls) {
      expect(url).toBe("/api/v1/reports/" + report.id + "/outline");
      expect(opts.method).toBe("POST");
      expect(opts.headers["Idempotency-Key"]).toBe(key);
      expect(JSON.parse(opts.body)).toEqual({
        revision: 0,
        chapters: [{ ...chapters[0], title: "调整范围" }, ...chapters.slice(1)],
      });
    }
  });
  it.each([{ outline_locked: true }, { mode: "aihubmix" as const }])(
    "已确认或验证原稿不可改",
    (overrides) => {
      render(
        <OutlineEditor
          report={{ ...report, ...overrides }}
          onSaved={vi.fn()}
        />,
      );
      expect(screen.queryByRole("button")).toBeNull();
      expect(screen.getAllByRole("article")).toHaveLength(9);
    },
  );
});
