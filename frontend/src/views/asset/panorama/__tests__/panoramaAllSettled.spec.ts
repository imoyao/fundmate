/**
 * 资产总览 allSettled 守卫（#3862）。
 *
 * 回归形态：四个接口用 `Promise.all`，任一失败整体 catch，其余区块沿用初始 0 / 空，
 * 用户把「家庭净资产 0 元」当真实数据。判据：
 *   1. 用 `Promise.allSettled`，不再 `Promise.all(`；
 *   2. 汇总 / 桑基各自 error 态，失败置位而非写 0；
 *   3. 模板对应区块渲染 ErrorState（整卡 / 块内）并接 retry→fetchData。
 *
 * 判据纪律：断言完整子串，不是裸标识符。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const page = read("../index.vue");

describe("资产总览 allSettled（#3862）", () => {
  it("四接口用 allSettled，不再整体 Promise.all", () => {
    expect(page).toContain("Promise.allSettled([");
    expect(page).not.toContain("Promise.all([");
  });

  it("汇总 / 桑基各自错误态，失败置位而非写 0", () => {
    expect(page).toContain("const summaryError = ref(false)");
    expect(page).toContain("const sankeyError = ref(false)");
    expect(page).toContain("summaryError.value = true");
    expect(page).toContain("sankeyError.value = true");
  });

  it("汇总 / 桑基区块渲染 ErrorState 并接 retry→fetchData", () => {
    expect(page).toContain(
      'import ErrorState from "@/components/ErrorState/index.vue"'
    );
    expect(page).toContain('message="资产汇总加载失败"');
    expect(page).toContain('message="资产构成流向加载失败"');
    expect(page).toContain('@retry="fetchData"');
  });
});
