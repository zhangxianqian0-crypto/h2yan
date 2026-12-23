// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, it, expect, vi } from "vitest";
import ProjectForm from "@/components/project-form";

vi.mock("@/lib/internal", () => ({ INTERNAL_TEXT: true }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const initial = { description: "", request_id: "workspace", sample: null };
function setup() {
  const send = vi.fn();
  vi.stubGlobal("fetch", send);
  const commit = vi.fn();
  render(
    <ProjectForm initial={initial} samples={[]} problem="" onCommit={commit} />,
  );
  const input = screen.getByLabelText("项目需求");
  const save = screen.getByRole("button", { name: "存草稿" });
  return { input, save, commit, send };
}

it("存草稿立即写入当前需求，不新建报告或触发生成", async () => {
  const { input, save, commit, send } = setup();
  expect(save.hasAttribute("disabled")).toBe(true);
  const description = "虚构绿氢园区";
  send.mockResolvedValueOnce(Response.json({ ...initial, description }));
  fireEvent.change(input, { target: { value: description } });
  fireEvent.click(save);
  await screen.findByText("草稿已保存");
  expect(send).toHaveBeenCalledOnce();
  expect(send.mock.calls[0][0]).toBe("/api/v1/draft");
  expect(JSON.parse(send.mock.calls[0][1].body)).toMatchObject({
    description,
    previous_description: "",
  });
  expect(commit).not.toHaveBeenCalled();
  expect(screen.getByDisplayValue(description)).toBe(input);
});

it("自动保存进行时手动保存会排队，并使用最近一次写入的版本", async () => {
  const { input, save, send } = setup();
  const first = "绿氢";
  const description = "绿氢储运";
  let finish!: (value: Response) => void;
  send
    .mockReturnValueOnce(
      new Promise<Response>((resolve) => {
        finish = resolve;
      }),
    )
    .mockResolvedValueOnce(Response.json({ ...initial, description }));
  fireEvent.change(input, { target: { value: first } });
  await waitFor(() => expect(send).toHaveBeenCalledOnce(), { timeout: 2000 });
  fireEvent.change(input, { target: { value: description } });
  fireEvent.click(save);
  finish(Response.json({ ...initial, description: first }));
  await screen.findByText("草稿已保存");
  expect(send).toHaveBeenCalledTimes(2);
  expect(JSON.parse(send.mock.calls[1][1].body)).toMatchObject({
    description,
    previous_description: first,
  });
});

it("草稿失败后保留文字，可直接重试", async () => {
  const { input, save, send, commit } = setup();
  const description = "虚构制氢站";
  send
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce(Response.json({ ...initial, description }));
  fireEvent.change(input, { target: { value: description } });
  fireEvent.click(save);
  await screen.findByText("草稿未保存");
  expect(screen.getByDisplayValue(description)).toBe(input);
  fireEvent.click(save);
  await screen.findByText("草稿已保存");
  expect(send).toHaveBeenCalledTimes(2);
  expect(commit).not.toHaveBeenCalled();
});

it("清空已恢复的草稿后显示新建标题并禁用存草稿", () => {
  render(
    <ProjectForm
      initial={{ ...initial, description: "示范站" }}
      samples={[]}
      problem=""
      onCommit={vi.fn()}
    />,
  );
  fireEvent.change(screen.getByLabelText("项目需求"), {
    target: { value: "" },
  });
  expect(screen.getByRole("heading").textContent).toBe("新建可研报告");
  expect(
    screen.getByRole("button", { name: "存草稿" }).hasAttribute("disabled"),
  ).toBe(true);
});
