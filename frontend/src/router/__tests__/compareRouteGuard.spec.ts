/**
 * 对比页路由守卫（#1969）：
 * `/compare/:assetType?` 必须排在 `ProductDetail` 的 `/:assetType/:symbol` 之前，
 * 否则 /compare/fund 会被详情路由吞掉（assetType="compare", symbol="fund"）。
 */
import { describe, expect, it } from "vitest";
import compare from "../modules/compare";
import product from "../modules/product";
import { ascending } from "../utils";

describe("对比页路由顺序（#1969）", () => {
  it("ProductCompare 的 rank 小于 ProductDetail", () => {
    const routes = ascending([compare, product] as never[]);
    expect((routes[0] as { name?: string }).name).toBe("ProductCompare");
    expect((routes[1] as { name?: string }).name).toBe("ProductDetail");
  });

  it("对比页不进侧边栏", () => {
    expect(compare.meta.showLink).toBe(false);
  });
});
