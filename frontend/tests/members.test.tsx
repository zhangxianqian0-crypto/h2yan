// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { it, expect, vi, beforeAll, afterEach } from "vitest";
import { RoleContext } from "@/lib/roles";
import { Members } from "@/components/members";
import { Library } from "@/components/library";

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
it.each(["admin", "researcher"] as const)("非超管 %s 不加载名单", (role) => {
  const request = vi.fn();
  vi.stubGlobal("fetch", request);
  render(
    <RoleContext.Provider value={role}>
      <Members />
    </RoleContext.Provider>,
  );
  expect(screen.getByText(/仅超级管理员/)).toBeDefined();
  expect(request).not.toHaveBeenCalled();
});
it("调整前能核对变更和取消，不提交未确认的角色", async () => {
  const request = vi.fn(async () =>
    Response.json([
      { id: "lin", name: "林研究员", role: "researcher", revision: 2 },
    ]),
  );
  vi.stubGlobal("fetch", request);
  render(
    <RoleContext.Provider value="super">
      <Members />
    </RoleContext.Provider>,
  );
  fireEvent.click(await screen.findByText("调整角色"));
  fireEvent.click(screen.getByText("管理员"));
  expect(screen.getByText(/将从研究员调整为管理员/)).toBeDefined();
  fireEvent.click(screen.getByText("取消"));
  expect(request).toHaveBeenCalledTimes(1);
});
it.each(["admin", "researcher", "super"] as const)(
  "资料管理入口根据角色展示 %s",
  async (role) => {
    const request = vi.fn(async () =>
      Response.json([
        {
          id: "a",
          name: "说明.txt",
          kind: "txt",
          size: 12,
          created: "2026",
          state: "ready",
          pages: 1,
          error: null,
        },
      ]),
    );
    vi.stubGlobal("fetch", request);
    render(
      <RoleContext.Provider value={role}>
        <Library />
      </RoleContext.Provider>,
    );
    await screen.findByText("说明.txt");
    for (const title of ["回收站", "删除", "覆盖"])
      expect(!!screen.queryByText(title)).toBe(role !== "researcher");
  },
);
