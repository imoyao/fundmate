// frontend/src/api/products/fundEvidence.ts
// P6-3 深度证据全系统复用（#4196）：基金详情页「持有人与利润」与经理详情页复用块。
// 与经理深度报告同源；所有缺失字段显式 null + reason，不估算、不填 0、不打分推荐。
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";
import type {
  CareerGap,
  CareerSegment,
  CareerStability,
  ManagerCareerResult
} from "./managerCareer";

export interface FundEvidenceCompleteness {
  /** 四项定期报告事实中已披露的项数 */
  covered: number;
  total: number;
  coverage: "available" | "partial" | "unavailable";
  /** 未披露项中文名清单 */
  missing: string[];
  basis: string;
  reason: string | null;
}

export interface FundEvidenceSummary {
  coverage: "available" | "partial" | "unavailable";
  available: boolean;
  period: string | null;
  /** 机构占总份额比例（%），null = 未披露 */
  institution_ratio: number | null;
  /** 基金经理自持份额区间原文（万份），不以员工持有冒充 */
  manager_holding_range: string | null;
  manager_holding_lower_wan: number | null;
  /** 过去一年盈利投资者数量占比（%） */
  profitable_investor_ratio: number | null;
  /** 本期加权平均净值利润率（%，基金层面资金加权近似） */
  weighted_avg_nav_profit_rate: number | null;
  /** 本期份额净值增长率（%，时间加权） */
  nav_growth_rate: number | null;
  /** 资金加权差 = 加权利润率 − 份额净值增长率（百分点），仅同期均有时给值 */
  weighted_minus_time_pp: number | null;
  weighted_gap_reason: string | null;
  /** 客观事实：定期报告是否已披露经理自持份额区间（非「利益一致」评价） */
  alignment_disclosed: boolean;
  evidence_completeness: FundEvidenceCompleteness;
  basis: string;
  alignment_basis: string;
  reason: string | null;
}

export interface HolderStructureBlock {
  coverage: string;
  available: boolean;
  period: string | null;
  institution_ratio: number | null;
  retail_ratio: number | null;
  /** 定期报告不披露精确占比，恒为 null；区间见 manager_holding */
  manager_holding_ratio: number | null;
  employee_holding_ratio: number | null;
  manager_holding: {
    period: string | null;
    range_text: string;
    unit: string;
    lower_wan: number | null;
    upper_wan: number | null;
    manager_name: string | null;
    source: string;
    art_code: string | null;
  } | null;
  manager_holding_reason: string | null;
  holder_accounts: number | null;
  avg_shares_per_account: number | null;
  employee_shares: number | null;
  profitable_investor_ratio: number | null;
  reason: string | null;
  basis: string;
}

export interface ProfitFeesBlock {
  coverage: string;
  available: boolean;
  period: string | null;
  period_profit: number | null;
  realized_profit: number | null;
  fair_value_change: number | null;
  trading_fee_ratio: number | null;
  fees: {
    available: boolean;
    complete: boolean;
    management_fee_pct: number | null;
    custody_fee_pct: number | null;
    sales_service_fee_pct: number | null;
    total_operating_fee_pct: number | null;
  } | null;
  actual_fees: {
    period: string;
    unit: string;
    management_fee: number | null;
    custody_fee: number | null;
    sales_service_fee: number | null;
    trading_fee: number | null;
  } | null;
  weighted_avg_nav_profit_rate: number | null;
  nav_growth_rate: number | null;
  return_caliber_note: string;
  scale_decomposition: {
    period: string;
    begin_net_assets_yi: number | null;
    end_net_assets_yi: number | null;
    period_profit_yuan: number | null;
    net_subscription_implied_yi: number | null;
    begin_shares: number | null;
    subscribe_shares: number | null;
    redeem_shares: number | null;
    end_shares: number | null;
    net_share_change: number | null;
    basis: string;
    reason: string | null;
  } | null;
  trading_discipline: {
    period: string;
    stock_buy_cost: number | null;
    stock_sell_income: number | null;
    annualized_side_turnover_pct: number | null;
    weighted_pb?: number | null;
    sell_realized_pnl_rate?: number | null;
    field_reasons?: {
      weighted_pb?: string | null;
      sell_realized_pnl_rate?: string | null;
    } | null;
    basis: string;
    reason: string | null;
  } | null;
  /** #4215：年化总成本率（本期费用合计 ÷ 同报告期末净资产 × 年化系数） */
  annualized_total_cost_pct?: number | null;
  annualized_total_cost?: {
    period: string | null;
    total_expense_yuan: number | null;
    net_assets_yi: number | null;
    annualization_factor: number | null;
    annualized_total_cost_pct: number | null;
    basis: string;
    reason: string | null;
  } | null;
  reason: string | null;
}

/** 基金详情页「持有人与利润」模块（GET /api/products/fund-evidence/） */
export interface FundHolderProfitResult extends FundEvidenceSummary {
  holder_structure: HolderStructureBlock | null;
  profit_fees: ProfitFeesBlock | null;
  fund_return_caliber: {
    coverage: string;
    available: boolean;
    period: string | null;
    weighted_avg_nav_profit_rate: number | null;
    nav_growth_rate: number | null;
    profitable_investor_ratio: number | null;
    basis: string;
    reason: string | null;
  } | null;
  holding_layers: {
    coverage: string;
    available: boolean;
    annualized_side_turnover_pct: number | null;
    effective_count: number | null;
    fragment_count: number | null;
    basis: string;
    reason: string | null;
  } | null;
  institution_trend: {
    period: string;
    institution_ratio: number | null;
    retail_ratio: number | null;
    source: string;
  }[];
  /** 与用户账户「累计收益」/ 账户 XIRR 的口径区分说明 */
  account_caliber_note: string;
}

/** 经理详情页复用块（GET /api/products/manager-evidence/） */
export interface ManagerEvidenceReuseResult {
  coverage: string;
  available: boolean;
  basis: string;
  reason: string | null;
  product_matrix: {
    coverage: string;
    available: boolean;
    basis: string;
    unavailable_reason: string;
    reason: string | null;
    rows: {
      fund_code: string;
      fund_name: string | null;
      tenure_annual_return: number | null;
      max_drawdown: number | null;
      net_assets_yi: number | null;
      institution_ratio: number | null;
      manager_holding_range: string | null;
      total_operating_fee_pct: number | null;
      peer_return_percentile: number | null;
      reason: string | null;
    }[];
  };
  representative_fund_code: string | null;
  representative_holding: HolderStructureBlock["manager_holding"];
  career_timeline: {
    coverage: string;
    window: string;
    include_history: boolean;
    identity_status: string;
    segments: CareerSegment[];
    gaps: CareerGap[];
    breakpoints: { date: string; kind: string; company_name: string }[];
    company_bands: ManagerCareerResult["company_bands"];
    benchmark_code: string;
    reason: string | null;
  };
  cross_company: CareerStability;
  career_window: {
    default: string;
    options: string[];
    benchmark_code: string;
  };
}

export function getFundEvidence(code: string) {
  return http.request<ApiResponse<FundHolderProfitResult>>(
    "get",
    "/api/products/fund-evidence/",
    { params: { code } }
  );
}

export function getManagerEvidence(mgrCode: string) {
  return http.request<ApiResponse<ManagerEvidenceReuseResult>>(
    "get",
    "/api/products/manager-evidence/",
    { params: { mgr_code: mgrCode } }
  );
}
