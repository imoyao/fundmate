/**
 * 探市移除确认/撤销 + 分红空态守卫（#3870）。
 *
 * 回归形态：
 *   1. 探市移除确认框泛化「确定」、不带资产名、成功后无撤销 → 误删无退路；
 *   2. 分红页成功但无数据时整块空白（无空态）。
 *
 * 判据纪律：断言完整子串，不是裸标识符。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const table = read("../components/ExploreWatchlistTable.vue");
const explore = read("../composables/useExploreWatchlist.ts");
const dividends = read("../../asset/dividends/index.vue");

describe("探市移除确认 / 撤销（#3870）", () => {
  it("确认框回显资产名、按钮「移除」而非泛化「确定」", () => {
    expect(table).toContain("确定从观察列表移除「");
    expect(table).toContain('confirmButtonText: "移除"');
    expect(table).not.toContain('confirmButtonText: "确定"');
  });

  it("成功提示带资产名 + 撤销，撤销恢复回观察列表", () => {
    expect(explore).toContain("已移除「");
    expect(explore).toContain("撤销");
    expect(explore).toContain("undoRemove");
    expect(explore).toContain("已恢复「");
  });
});

describe("分红空态（#3870）", () => {
  it("成功但无数据时渲染空态，而非整块空白", () => {
    expect(dividends).toContain(
      'import ErrorState from "@/components/ErrorState/index.vue"'
    );
    expect(dividends).toContain("近 12 个月暂无分红记录");
    // 空态与 errorMsg / summary 是并列分支（v-else）
    expect(dividends).toContain('kind="empty"');
  });
});
