/**
 * 对比页路由守卫（#1969）：
 * `/compare/:assetType?` 必须排在 `ProductDetail` 的 `/:assetType/:symbol` 之前，
 * 否则 /compare/fund 会被详情路由吞掉（assetType="compare", symbol="fund"）。
 *
 * 只断言两模块显式声明的 rank，不 import router/utils：
 * utils 顶部 `import { router } from "./index"`、index 又调 utils.ascending，
 * 单测直接 import utils 会触发 TDZ 循环依赖（与 #3328 同款，实测已踩）。
 */
import { describe, expect, it } from "vitest";
import compare from "../modules/compare";
import product from "../modules/product";

describe("对比页路由顺序（#1969）", () => {
  it("ProductCompare 的 rank 小于 ProductDetail", () => {
    expect(typeof compare.meta.rank).toBe("number");
    expect(typeof product.meta.rank).toBe("number");
    expect(compare.meta.rank!).toBeLessThan(product.meta.rank!);
  });

  it("对比页不进侧边栏", () => {
    expect(compare.meta.showLink).toBe(false);
  });
});
