import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

/**
 * 组合体检（#1941）：加权持有成本 + 组合级风险。
 *
 * 口径全在后端（`services/portfolio/portfolio_cost.py` / `services/analytics/portfolio_risk.py`）：
 * - 加权年化费率 = Σ 持仓权重 × 该基金（管理费+托管费+销售服务费），分母固定为全部
 *   基金持仓市值、**不归一化**，缺费率的基金进 `missing` 并拉低 `coverage_pct`；
 * - 组合风险由收益日历的逐日盈亏/净资产派生（与 TWR 同源），年化波动率 ×√252，
 *   样本不足 60 个日收益时四项为 null 并带 `reason`——缺数不补 0。
 */
export interface PortfolioCostMissing {
  fund_code: string;
  fund_name: string | null;
  weight_pct: number | null;
  missing_fields: string[];
}

export interface PortfolioCostFund {
  fund_code: string;
  fund_name: string | null;
  weight_pct: number | null;
  annual_rate_pct: number | null;
  annual_cost_cents: number;
}

export interface PortfolioCostData {
  available: boolean;
  reason: string | null;
  source: string | null;
  as_of: string | null;
  age_note: string | null;
  degraded: boolean;
  total_market_value_cents: number;
  fund_count: number;
  weighted_annual_rate_pct: number | null;
  weighted_annual_rate_bp: number | null;
  annual_cost_cents: number | null;
  coverage_pct: number | null;
  covered_market_value_cents: number | null;
  covered_fund_count: number | null;
  missing: PortfolioCostMissing[];
  missing_count: number;
  top_funds: PortfolioCostFund[];
  disclaimer: string;
  caveats: string[];
  scope?: string;
}

export interface PortfolioRiskData {
  available: boolean;
  reason: string | null;
  source: string | null;
  as_of: string | null;
  age_note: string | null;
  degraded: boolean;
  scope: string;
  window_days: number;
  window_start: string;
  window_end: string;
  annual_volatility: number | null;
  sharpe: number | null;
  var_95: number | null;
  var_95_yuan: number | null;
  annual_return: number | null;
  max_drawdown_pct: number | null;
  sample_returns: number;
  risk_free_rate_pct: number | null;
  caveats: string[];
  disclaimer: string;
}

export function getPortfolioCost(params?: {
  ledger_id?: number;
  portfolio_id?: number;
}) {
  return http.request<ApiResponse<PortfolioCostData>>(
    "get",
    "/api/funds/portfolio-cost/",
    { params }
  );
}

export function getPortfolioRisk(params?: {
  ledger_id?: number;
  portfolio_id?: number;
}) {
  return http.request<ApiResponse<PortfolioRiskData>>(
    "get",
    "/api/funds/portfolio-risk/",
    { params }
  );
}
