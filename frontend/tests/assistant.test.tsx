// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, it, expect, vi } from "vitest";
import {
  Assistant,
  CopyButton,
  selectedRange,
  chapterText,
} from "@/components/assistant";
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
it("取消优化不提交正文和任务", async () => {
  const send = vi.fn(async () => Response.json([]));
  vi.stubGlobal("fetch", send);
  render(
    <Assistant
      id="r"
      linked
      versions={Array(9).fill(1)}
      onApply={() => {
        throw Error();
      }}
    />,
  );
  fireEvent.click(screen.getByText("一键优化"));
  fireEvent.click(screen.getByText("取消"));
  expect(send).toHaveBeenCalledTimes(1);
  expect(send).toHaveBeenCalledWith(
    "/api/v1/reports/r/assistant",
    expect.objectContaining({ method: "GET" }),
  );
});
it("按字符定位选区，跨节禁用", () => {
  const { container } = render(
    <div className="passage">
      <p data-n="2" data-version="4" data-section="1">
        🌱 需求核查
      </p>
      <p>交付</p>
    </div>,
  );
  const [a, b] = container.querySelectorAll("p");
  const range = document.createRange();
  range.setStart(a.firstChild!, 2);
  range.setEnd(a.firstChild!, 5);
  const s = getSelection()!;
  s.removeAllRanges();
  s.addRange(range);
  expect(selectedRange()).toEqual({
    n: 2,
    section: 1,
    offset: 2,
    versions: [4],
    selected: "需求",
  });
  range.setEnd(b.firstChild!, 1);
  expect(selectedRange()).toBeUndefined();
});
it("剪贴板不可用时保留段落和出处供手动复制", async () => {
  const send = vi.fn();
  vi.stubGlobal("fetch", send);
  const text = chapterText({
    n: 1,
    title: "总论",
    items: ["范围"],
    paragraphs: ["项目"],
    references: { "1": "说明 · 第2页" },
  });
  render(<CopyButton id="r" n={1} text={text} />);
  fireEvent.click(screen.getByText("复制本章"));
  expect(
    ((await screen.findByLabelText("待复制正文")) as HTMLTextAreaElement).value,
  ).toContain("项目\n出处：说明 · 第2页");
  expect(send).not.toHaveBeenCalled();
});
