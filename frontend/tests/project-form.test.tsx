// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import Outline from "@/components/outline";

const draft = {
  description: "虚构的风电制氢项目",
  sample: null,
  request_id: "a".repeat(32),
};
const report = {
  id: "1".repeat(32),
  revision: 0,
  description: draft.description,
  name: "测试",
  created: "2026-12-22",
  mode: "real",
  result: null,
  error: null,
  status: "draft",
};
const ready = {
  ...report,
  status: "ready",
  result: {
    info: {
      name: "测试",
      location: "待补充",
      scale: "待补充",
      client: "待补充",
      technology: "待补充",
    },
    chapters: Array.from({ length: 9 }, (_, i) => ({
      title: "章" + i,
      items: ["需求", "现状", "建议"],
    })),
  },
};
const requests: string[] = [];
let sent = false;
let configured = true;
let workspaceHub = false;
let body: Record<string, unknown> | undefined;
beforeEach(() => {
  sent = false;
  configured = true;
  workspaceHub = false;
  body = undefined;
  requests.length = 0;
  vi.stubGlobal("requestAnimationFrame", () => 1);
  vi.stubGlobal("cancelAnimationFrame", () => {});
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const path = url.slice("/api/v1".length);
      requests.push(init.method + " " + path);
      if (path === "/config")
        return Response.json({
          verification: false,
          real_available: configured,
          aihubmix_available: workspaceHub && configured,
          workspace_hub: workspaceHub,
        });
      if (path === "/reports") return Response.json(report);
      if (path.endsWith("/generate")) {
        sent = true;
        body = JSON.parse(String(init.body));
        return new Response(
          "event: done\ndata: " + JSON.stringify(ready) + "\n\n",
        );
      }
      if (path === "/reports/" + report.id)
        return Response.json(sent ? ready : report);
      throw Error("unexpected request");
    }),
  );
  render(<Outline inline fresh={{ draft, samples: [] }} />);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
it("生成服务未配置时保留可编辑的输入，不创建报告", async () => {
  configured = false;
  fireEvent.click(screen.getByText("生成报告"));
  await screen.findByText("暂时无法生成");
  expect(screen.getByText("生成报告").classList.contains("primary")).toBe(true);
  expect(screen.queryByText("仅保存")).toBeNull();
  expect(screen.queryByText("重新检查")).toBeNull();
  expect(screen.queryByText("生成服务未配置")).toBeNull();
  expect(
    (screen.getByLabelText("项目需求") as HTMLTextAreaElement).readOnly,
  ).toBe(false);
  expect(requests).toEqual(["GET /config"]);
});
it("服务恢复后用同一个主按钮重试，仍须确认费用", async () => {
  configured = false;
  const generate = screen.getByRole("button", { name: "生成报告" });
  fireEvent.click(generate);
  await screen.findByRole("alert");
  configured = true;
  expect(screen.getByText("生成报告")).toBe(generate);
  fireEvent.click(generate);
  expect(
    ((await screen.findByRole("checkbox")) as HTMLInputElement).checked,
  ).toBe(false);
  expect((screen.getByText("确认生成") as HTMLButtonElement).disabled).toBe(
    true,
  );
  expect(screen.queryByRole("alert")).toBeNull();
  expect(requests).toEqual(["GET /config", "GET /config"]);
});
it("取消生成无报告和生成请求，重新检查需重新同意", async () => {
  fireEvent.click(screen.getByText("生成报告"));
  fireEvent.click(await screen.findByRole("checkbox"));
  fireEvent.click(screen.getByText("暂不生成"));
  fireEvent.click(screen.getByText("生成报告"));
  expect(
    ((await screen.findByRole("checkbox")) as HTMLInputElement).checked,
  ).toBe(false);
  expect(requests).toEqual(["GET /config", "GET /config"]);
});
it("模拟境内服务的提交顺序，确认前不创建，确认后一次创建且一次生成", async () => {
  fireEvent.click(screen.getByText("生成报告"));
  const submit = await screen.findByText("确认生成");
  fireEvent.click(submit);
  expect(requests).toEqual(["GET /config"]);
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(submit);
  fireEvent.click(submit);
  await waitFor(() => expect(screen.getAllByRole("article")).toHaveLength(9));
  expect(requests.filter((s) => s.startsWith("POST"))).toEqual([
    "POST /reports",
    "POST /reports/" + report.id + "/generate",
  ]);
  expect(body).toEqual({
    expected_description: draft.description,
    consent: true,
    allow_cross_border: false,
  });
  expect(screen.getByText("编辑大纲")).toBeDefined();
});

it("正式大纲按次确认出境、计费，保存后仍可编辑", async () => {
  workspaceHub = true;
  fireEvent.click(screen.getByText("生成报告"));
  await screen.findByText(/AIHubMix 境外处理/);
  expect(screen.getByText(/0.20 元/)).toBeDefined();
  expect(screen.queryByText(/虚构样例/)).toBeNull();
  const submit = screen.getByText("确认生成") as HTMLButtonElement;
  expect(submit.disabled).toBe(true);
  fireEvent.click(screen.getByRole("checkbox", { name: /允许出境/ }));
  fireEvent.click(submit);
  await screen.findByText("编辑大纲");
  expect(body).toEqual({
    expected_description: draft.description,
    consent: true,
    allow_cross_border: true,
    authorized_hub_text: true,
  });
  expect(requests.filter((x) => x.endsWith("/generate"))).toHaveLength(1);
});
