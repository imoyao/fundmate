// frontend/src/api/products/managerCompare.ts
// 基金经理横向对比（#1945 · #1941 P1）：2–4 位经理并排，只读事实。
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";
import type { StyleLabel } from "./manager";

/** 单个指标方向：`true` = 数值越大越好（来自后端权威表，前端不重抄） */
export type MetricDirections = Record<string, boolean>;

/** 风格漂移序列点（月度主导风格） */
export interface ManagerStyleDriftPoint {
  stat_date: string;
  dominant: string | null;
}

/**
 * 代表作基金的风格箱漂移事实。
 *
 * 只看**代表作基金**：在管基金加权需要「每只基金在总规模里的权重」，那份权重未落库，
 * 等权平均凑一个「经理级风格箱」等于造数字。
 */
export interface ManagerStyleDrift {
  available: boolean;
  reason: string | null;
  fund_code: string | null;
  point_count: number;
  first_period: string | null;
  latest_period: string | null;
  first_dominant: string | null;
  latest_dominant: string | null;
  switch_count: number;
  switched: boolean;
  series: ManagerStyleDriftPoint[];
}

/** 与 `fund_compare` 同一张快照：口径不符 / 无快照时为 null（不拿 0 冒充） */
export interface ManagerRiskSnapshot {
  as_of: string;
  fund_type_id: number | null;
  window_label: string;
  sample_points: number;
  basis: string;
  metrics: Record<string, number | null>;
}

/** 一位经理的一列 */
export interface ManagerCompareColumn {
  mgr_code: string;
  name: string;
  company: string | null;
  mgr_type: string | null;
  fund_count: number;
  sum_scale: number | null;
  scale_display: {
    text: string;
    value: number;
    unit: string;
    basis: string;
  } | null;
  best_return: number | null;
  best_return_display: { text: string; value: number; basis: string } | null;
  tenure_display: { years: number; text: string; basis: string } | null;
  representative: {
    fund_code: string;
    fund_name: string;
    fund_type: string | null;
    start_date: string | null;
    tenure_days: number;
    annualized_return: number | null;
    is_co_managed: boolean;
    is_classic: boolean;
    basis: string;
  } | null;
  holding_basis: "full" | "top10" | null;
  holding_basis_label: string | null;
  report_period: string | null;
  total_ratio: number | null;
  style_labels: StyleLabel[];
  style_drift: ManagerStyleDrift;
  risk: ManagerRiskSnapshot | null;
  peer_percentiles: Record<string, number>;
  empty_reason?: string | null;
}

/** 共同重仓股（两侧占净值比 + 取小） */
export interface ManagerOverlapHolding {
  stock_code: string;
  stock_name: string;
  ratio_a: number;
  ratio_b: number;
  min_ratio: number;
}

/** 两位经理代表作的重仓重叠（口径不同则 `available=false` + `reason`） */
export interface ManagerOverlapPair {
  mgr_code_a: string;
  mgr_code_b: string;
  fund_code_a?: string | null;
  fund_name_a?: string | null;
  fund_code_b?: string | null;
  fund_name_b?: string | null;
  report_period_a?: string | null;
  report_period_b?: string | null;
  available: boolean;
  reason?: string | null;
  holding_basis?: string | null;
  jaccard?: number | null;
  weighted_overlap?: number | null;
  common_count?: number;
  common_holdings?: ManagerOverlapHolding[];
  identical_holdings?: boolean;
}

/** 经理横向对比结果（`GET /api/products/manager-compare/`） */
export interface ManagerCompareResult {
  managers: ManagerCompareColumn[];
  overlaps: ManagerOverlapPair[];
  same_type: boolean;
  comparison_basis: "absolute" | "percentile";
  metric_directions: MetricDirections;
  caveats: string[];
  source: string;
  disclaimer: string;
}

/**
 * 2–4 位基金经理横向对比。
 *
 * `mgr_codes` 逗号分隔（可带 `MGR_` 前缀，归一在后端收口——前端不自己剥）。
 * 人数不在 2–4 之间 → 400（带原因，不静默截断）；任一经理不存在 → 404。
 */
export function getManagerCompare(params: { mgr_codes: string }) {
  return http.request<ApiResponse<ManagerCompareResult>>(
    "get",
    "/api/products/manager-compare/",
    { params }
  );
}
