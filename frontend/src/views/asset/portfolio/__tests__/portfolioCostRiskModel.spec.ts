/**
 * 组合持有成本与风险面板纯逻辑回归网（#1941）。
 *
 * 钉三件容易做错的事：
 * 1. **缺数一律「—」不补 0**（「算不出来」与「正好是 0」是两件事）；
 * 2. 后端 `degraded=true` 必须走降级态，不能渲染成一排 0；
 * 3. 缺费率基金要说清「分母不归一化」。
 */
import { describe, it, expect } from "vitest";
import {
  describeMissingFees,
  describeRiskSample,
  fmtNum,
  fmtPct,
  resolveCostRiskState
} from "../portfolioCostRiskModel";
import type {
  PortfolioCostData,
  PortfolioRiskData
} from "@/api/portfolioChecks";

const cost = (over: Partial<PortfolioCostData> = {}): PortfolioCostData => ({
  available: true,
  reason: null,
  source: "positions / fee_ratios",
  as_of: "2026-12-23",
  age_note: null,
  degraded: false,
  total_market_value_cents: 100000,
  fund_count: 2,
  weighted_annual_rate_pct: 0.8,
  weighted_annual_rate_bp: 80,
  annual_cost_cents: 800,
  coverage_pct: 100,
  covered_market_value_cents: 100000,
  covered_fund_count: 2,
  missing: [],
  missing_count: 0,
  top_funds: [],
  disclaimer: "客观参考，非投资建议",
  caveats: [],
  ...over
});

const risk = (over: Partial<PortfolioRiskData> = {}): PortfolioRiskData => ({
  available: true,
  reason: null,
  source: "pnl_calendar（逐日盈亏 / 净资产）",
  as_of: "2026-12-23",
  age_note: null,
  degraded: false,
  scope: "family",
  window_days: 365,
  window_start: "2025-12-23",
  window_end: "2026-12-23",
  annual_volatility: 12.5,
  sharpe: 0.8,
  var_95: -1.2,
  var_95_yuan: -1200,
  annual_return: 10.5,
  max_drawdown_pct: 8.3,
  sample_returns: 240,
  risk_free_rate_pct: 1.5,
  caveats: [],
  disclaimer: "客观参考，非投资建议",
  ...over
});

describe("数值格式化：缺数一律「—」", () => {
  it("null / undefined 显示「—」而不是 0", () => {
    expect(fmtPct(null)).toBe("—");
    expect(fmtPct(undefined)).toBe("—");
    expect(fmtNum(null)).toBe("—");
  });

  it("0 是合法值，照常显示 0.00%（不是「—」）", () => {
    expect(fmtPct(0)).toBe("0.00%");
    expect(fmtNum(0)).toBe("0.00");
  });

  it("按位数保留小数", () => {
    expect(fmtPct(0.8, 4)).toBe("0.8000%");
    expect(fmtNum(0.804, 2)).toBe("0.80");
  });
});

describe("面板状态", () => {
  it("任一后端响应 degraded 即降级态", () => {
    expect(resolveCostRiskState(cost({ degraded: true }), risk())).toBe(
      "degraded"
    );
    expect(resolveCostRiskState(cost(), risk({ degraded: true }))).toBe(
      "degraded"
    );
  });

  it("未降级就是可算态（available=false 也走「可算」由 reason 兜底）", () => {
    expect(resolveCostRiskState(cost({ available: false }), risk())).toBe(
      "ready"
    );
    expect(resolveCostRiskState(null, null)).toBe("ready");
  });
});

describe("口径文案", () => {
  it("缺费率基金说清分母不归一化，无缺口时为空串", () => {
    expect(describeMissingFees(cost({ missing_count: 0 }))).toBe("");
    const text = describeMissingFees(cost({ missing_count: 2 }));
    expect(text).toContain("2 只");
    expect(text).toContain("不归一化");
  });

  it("风险样本行带样本数与截至日，缺日期写「—」", () => {
    expect(describeRiskSample(risk())).toBe(
      "样本 240 个日收益 · 截至 2026-12-23"
    );
    expect(describeRiskSample(risk({ as_of: null }))).toContain("截至 —");
  });
});
