import { it, expect } from "vitest";
import { consume, Detail, Summary } from "@/lib/api";

function chunks(s: string) {
  const bytes = new TextEncoder().encode(s);
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const b of bytes) controller.enqueue(Uint8Array.of(b));
      controller.close();
    },
  });
}
const draft = {
  id: "a".repeat(32),
  name: "未命名报告",
  description: "测试",
  status: "draft",
  created: "2026-12-22",
  mode: "demo",
  result: null,
  error: null,
};
it("拒绝未知状态", () =>
  expect(Summary.safeParse({ ...draft, status: "unknown" }).success).toBe(
    false,
  ));
it("拒绝空大纲成功响应", () =>
  expect(Detail.safeParse({ ...draft, status: "ready" }).success).toBe(false));
it("分字节读流、重置后仅保留后续输出", async () => {
  const values: string[] = [];
  const ready = {
    ...draft,
    status: "ready",
    result: {
      info: {
        name: "项目",
        client: "待补充",
        location: "宁夏",
        scale: "待补充",
        technology: "待补充",
      },
      chapters: Array.from({ length: 9 }, (_, i) => ({
        title: String(i),
        items: ["甲", "乙", "丙"],
      })),
    },
  };
  const stream = chunks(
    'event: chunk\ndata: {"text":"氢"}\n\nevent: chunk\ndata: {"reset":true,"text":"绿氢"}\n\nevent: done\ndata: ' +
      JSON.stringify(ready) +
      "\n\n",
  );
  expect(await consume(stream, (s) => values.push(s))).toEqual(ready);
  expect(values).toEqual(["氢", "绿氢"]);
});
it("未收终态按断流处理", async () =>
  await expect(
    consume(chunks('event: chunk\ndata: {"text":"test"}\n\n'), () => {}),
  ).rejects.toThrow("连接中断"));
it("后端错误终止读取", async () =>
  await expect(
    consume(
      chunks(
        'event: error\ndata: {"error":{"code":"BUDGET","message":"超出预算"}}\n\n',
      ),
      () => {},
    ),
  ).rejects.toThrow("超出预算"));
