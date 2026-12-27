/**
 * 详情页「基金资料」费率格补 A/C 平衡天数（2026-12-25，D3）——源码判据。
 *
 * 口径只有一份：`fund_fee_ledger.ac_balance_days` 由后端在 `fund-profile`
 * 响应里下发 `fee_rates.ac_balance_days` / `ac_balance_reason`，前端只展示，
 * 不重算、不编造 0 天。缺数时问号承载原因，符合 BasisTip 纪律（不铺正文）。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const section = read("../ProductFundSection.vue");
const apiType = read("../../../../api/products/fund.ts");

describe("基金资料 A/C 平衡天数展示位", () => {
  it("接口契约同时下发天数与缺数原因", () => {
    expect(apiType).toMatch(/ac_balance_days\?: number \| null;/);
    expect(apiType).toMatch(/ac_balance_reason\?: string \| null;/);
  });

  it("有值显示「X 天」，缺数降级 DASH 且问号挂原因", () => {
    expect(section).toMatch(/days == null \? null : `\$\{days\} 天`/);
    expect(section).toMatch(/acBalanceDays \|\| DASH/);
    expect(section).toMatch(/A\/C 平衡天数/);
    expect(section).toMatch(/acBalanceDays === null && acBalanceReason/);
    expect(section).toMatch(/aria-label="A\/C 平衡天数缺数原因"/);
  });

  it("前端只展示不下场计算，不与后端重复口径", () => {
    expect(section).not.toContain("build_fee_ledger");
    expect(section).not.toContain("sales_service");
  });
});
