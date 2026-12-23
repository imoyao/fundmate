/**
 * `stockDetailRoute` 判据（2026-12-23，源经理页前十大重仓「点了不跳」）。
 *
 * 前缀规则此前只存在于 ProductHoldingSection.vue 里；经理重重要建同样的链时，
 * 若各写一份，迟早一份改成「4/8 也拼 BJ」而另一份没改。收口到 utils 后由本文件钉住。
 */
import { describe, expect, it } from "vitest";
import { stockDetailRoute } from "@/utils/stockRoute";

describe("stockDetailRoute", () => {
  it("沪市 6 开头 → 带 SH 前缀的站内路由", () => {
    expect(stockDetailRoute("601899")).toContain("SH601899");
    expect(stockDetailRoute("601899")).toMatch(/^\/stock\/SH601899$/);
  });

  it("深市 0 / 3 开头 → SZ 前缀", () => {
    expect(stockDetailRoute("000001")).toContain("SZ000001");
    expect(stockDetailRoute("300750")).toContain("SZ300750");
  });

  it("北交所 / 港股 / 非六位一律空串（不建链，避免 404 死链）", () => {
    expect(stockDetailRoute("430139")).toBe("");
    expect(stockDetailRoute("830799")).toBe("");
    expect(stockDetailRoute("00700")).toBe("");
    expect(stockDetailRoute("")).toBe("");
    expect(stockDetailRoute(null)).toBe("");
    expect(stockDetailRoute(undefined)).toBe("");
  });

  it("容忍前后空格（上游常带空白）", () => {
    expect(stockDetailRoute(" 600519 ")).toContain("SH600519");
  });
});
