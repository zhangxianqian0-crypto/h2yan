// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeAll, it, expect, vi } from "vitest";
import { Picker, Library } from "@/components/library";
import { Confirmation } from "@/components/project-form";
import { WritingConfirm } from "@/components/writing-confirm";
import { Report } from "@/lib/api";
import { sendGeneration } from "@/lib/writing";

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
const local: Report = {
  id: "a".repeat(32),
  created: "",
  name: "报告",
  description: "项目",
  workspace_hub: true,
  revision: 2,
  mode: "real",
  status: "draft",
  error: null,
  result: null,
  source_ids: ["b".repeat(32)],
};
const doc = {
  id: "b".repeat(32),
  name: "待选资料.txt",
  size: 36,
  pages: 1,
  state: "ready",
  error: null,
  kind: "txt",
  created: "",
};
it("推荐资料仍需手动勾选，不默认关联", async () => {
  const apply = vi.fn();
  vi.stubGlobal("fetch", async (url: string) =>
    Response.json(
      url.endsWith("/search")
        ? [{ ...doc, doc: doc.id, page: 1, passage: "正文", page_text: "正文" }]
        : [doc, { ...doc, id: "other", name: "错误内容", state: "failed" }],
    ),
  );
  render(<Picker ids={[]} description="虚构项目" apply={apply} />);
  fireEvent.click(screen.getByText("关联参考资料"));
  await screen.findByText("项目推荐");
  expect(screen.queryByText("错误内容")).toBeNull();
  expect((screen.getByRole("checkbox") as HTMLInputElement).checked).toBe(
    false,
  );
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByText("确认选择（1）"));
  await waitFor(() => expect(apply).toHaveBeenCalledWith([doc.id]));
});
it("选用资料的项目只提交本机范围，不携带外部平台授权", async () => {
  const request = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () =>
      Response.json({
        confirmed: null,
        state: "unconfirmed",
        completed: 0,
        failed: 0,
        adopted: 0,
        rate: null,
        chapters: [],
      }),
  );
  vi.stubGlobal("fetch", request);
  await sendGeneration(local, { kind: "start" });
  expect(JSON.parse(String(request.mock.calls[0][1].body))).toEqual({
    consent: true,
    local_sources: [doc.id],
    expected_count: 9,
    revision: 2,
    confirmed: true,
  });
});
it("两次确认都说明资料留在本机", () => {
  render(<Confirmation mode="local" onClose={vi.fn()} onConfirm={vi.fn()} />);
  render(
    <WritingConfirm
      report={local}
      action={{ kind: "start" }}
      submit={vi.fn()}
      cancel={vi.fn()}
      busy={false}
    />,
  );
  expect(screen.queryByText(/AIHubMix/)).toBeNull();
  expect(screen.getAllByText(/本机检索/)).toHaveLength(2);
});
it("超过上限的文件不发上传请求", async () => {
  vi.stubGlobal("fetch", async () => Response.json([]));
  const { container } = render(<Library />);
  const input = container.querySelector('input[type="file"]')!;
  fireEvent.change(input, {
    target: { files: [{ name: "资料.pdf", size: 50 * 1024 * 1024 + 1 }] },
  });
  expect(await screen.findByText("文件超过 50 MB。")).toBeDefined();
});
