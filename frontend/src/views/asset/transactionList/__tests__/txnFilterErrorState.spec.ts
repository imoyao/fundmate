/**
 * 交易流水筛选失败态守卫（#3858）。
 *
 * 回归形态：切换筛选（如「全部」→「仅卖出」）时列表接口失败，却仍展示上一次筛选的
 * 旧数据 —— 用户会以为「这段时间没有卖出记录」。判据：
 *   1. resetAndFetch 切筛选前先清空 transactions；
 *   2. 首屏 / 切筛选失败（!isLoadMore）清空列表并置 listError；
 *   3. 模板 listError 时渲染 ErrorState 错误态并接 retry。
 *
 * 判据纪律：断言完整子串，不是裸标识符。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const page = read("../../TransactionList.vue");

describe("交易流水筛选失败态（#3858）", () => {
  it("切筛选先清空列表，不残留上一组筛选数据", () => {
    expect(page).toContain(
      "// #3858：先清空，避免切换筛选期间仍展示上一组筛选的旧数据"
    );
    expect(page).toContain("transactions.value = [];");
  });

  it("首屏/切筛选失败清空并置 listError（触底加载失败不动旧列表）", () => {
    expect(page).toContain("const listError = ref(false)");
    expect(page).toContain("if (!isLoadMore) transactions.value = [];");
    expect(page).toContain("listError.value = true;");
  });

  it("listError 时渲染 ErrorState 并接 retry→resetAndFetch", () => {
    expect(page).toContain(
      'import ErrorState from "@/components/ErrorState/index.vue"'
    );
    expect(page).toContain('v-if="listError"');
    expect(page).toContain('@retry="resetAndFetch"');
  });
});
