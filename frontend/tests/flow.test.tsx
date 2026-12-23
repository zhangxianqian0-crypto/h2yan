// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, it, expect, vi } from "vitest";
import { Confirmation } from "@/components/outline";
import Login from "@/app/login/page";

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
describe("费用与身份", () => {
  it.each(["real", "aihubmix"] as const)("%s 必须主动勾选", (mode) => {
    const submit = vi.fn();
    render(<Confirmation mode={mode} onClose={() => {}} onConfirm={submit} />);
    const b = screen.getByText("确认生成");
    fireEvent.click(b);
    expect(submit).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(b);
    expect(submit).toHaveBeenCalledOnce();
  });
  it("演示清楚标记不计费", () => {
    render(
      <Confirmation mode="demo" onClose={() => {}} onConfirm={() => {}} />,
    );
    expect(screen.getByText(/不产生费用/)).toBeDefined();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });
  it("空白邀请码不提交", () => {
    const send = vi.fn();
    vi.stubGlobal("fetch", send);
    render(<Login />);
    fireEvent.change(screen.getByLabelText("个人邀请码"), {
      target: { value: "   " },
    });
    fireEvent.click(screen.getByRole("button"));
    expect(screen.getByRole("alert").textContent).toMatch(/请输入/);
    expect(send).not.toHaveBeenCalled();
  });
});
