import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 抽屉流水「加载更多」守卫（2026-12-21 一致性改造）。
 *
 * 原实现写死 `page:1, per_page:50`，第 51 笔往后静默看不到——
 * 这比难看更糟：用户以为流水就这些，据此判断「缺的就是这笔」。
 * 这里用源码断言钉住：分页参数由变量驱动、有加载更多入口、
 * total 从后端信封提取、取尽后不再请求。
 */
const source = readFileSync(
  new URL("../ReconInvestmentTrail.vue", import.meta.url),
  "utf8"
);

describe("抽屉流水加载更多（不截断在第 50 笔）", () => {
  it("分页请求用变量页码，不再写死 page: 1", () => {
    expect(source).not.toContain("page: 1,");
    // 函数签名会被 prettier 按返回类型长度折行，判据拆成两个格式无关的片段
    expect(source).toMatch(/fetchPage\(\s*page: number/);
    expect(source).toContain("page,");
  });

  it("有「加载更多」入口，且按剩余笔数提示", () => {
    expect(source).toContain("加载更多");
    expect(source).toContain("async function loadMore()");
    expect(source).toContain("hasMore");
  });

  it("从后端信封提取 total，取尽后不再发请求", () => {
    expect(source).toContain("wrapped.total");
    expect(source).toContain("payload.total");
    expect(source).toContain("!hasMore.value");
  });

  it("两种信封都兼容（顶层 total 与 data.total）", () => {
    expect(source).toContain("Array.isArray(data)");
    expect(source).toContain("wrapped.items");
  });
});
