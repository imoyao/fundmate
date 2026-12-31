// frontend/src/api/products/compare.ts
// 统一产品对比端点（#1969）：行 × 列信封，基金 / 指数 / 基金经理共用一套渲染器。
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";
import type { CompareKind } from "@/composables/compareBasket";

export type CompareBasis = "absolute" | "percentile";
export type CompareVerdict = "best" | "close" | null;
export type CompareDirection = "higher" | "lower" | null;
export type CompareLayout = "table" | "matrix" | "cards";
export type CompareRange = "1M" | "3M" | "6M" | "1Y" | "3Y" | "5Y" | "ALL";

/** 事实行的内链目标（与 values 同序，可为 null） */
export interface CompareLink {
  asset_type: string;
  symbol: string;
}

/** 富文本单元格：名称在上、占比/参考值在下，可带新标签页内链 */
export interface CompareCellPart {
  label?: string | null;
  sub?: string | null;
  link?: CompareLink | null;
  /** 同一格多个可点片段（如多经理） */
  items?: { label: string; link?: CompareLink | null }[];
}

export interface CompareLimits {
  min: number;
  max: number;
  type?: CompareKind;
}

export interface CompareColumn {
  key: string;
  name: string;
  /** 展示代码；经理品类后端不下发内部 mgr_code，故可能为 null */
  code?: string | null;
  type_label?: string;
  badges?: string[];
  /** 给详情页跳转用的品类段（后端若下发则优先，否则按 kind 推导） */
  asset_type?: string;
  /** 基金经理品类：代表作名称（表头在经理名下以小字展示，§10.4） */
  representative_name?: string | null;
}

export interface CompareTrendPoint {
  0: string;
  1: number;
  length: 2;
}

export interface CompareTrendSeries {
  key: string;
  points: CompareTrendPoint[];
}

/** 服务端已把点归一化到 100（窗口起点），前端不自己算 */
export interface CompareTrend {
  range: CompareRange;
  available: boolean;
  reason: string | null;
  series: CompareTrendSeries[];
  /** 基金经理品类为 `representative`：走势以代表作基金净值代理（§10.4） */
  proxy?: "representative" | string | null;
}

export interface CompareTableRow {
  key: string;
  label: string;
  unit?: string | null;
  direction?: CompareDirection;
  /** 单位提示（hover 问号），不进页面正文 */
  tip?: string;
  values: (number | string | null)[];
  /** 与 values 等长，服务端按权威方向表算，前端不重抄 */
  verdict?: CompareVerdict[];
  /** 事实行内链（与 values 同序，可为 null）：如经理代表作跳基金详情 */
  links?: (CompareLink | null)[];
  /** 富文本单元格（与 values 同序）：持仓股票 / 现任经理等 */
  cell_parts?: (CompareCellPart | null)[];
  /** 分位态参考绝对值（如 '-18.40%'），与 values 同序，仅展示不判优 */
  reference_values?: (string | null)[];
}

export interface CompareBlock {
  key: string;
  title: string;
  layout: CompareLayout;
  /** 分位态标 'percentile'：行名附「同类分位」标签，values 为分位、reference_values 为绝对值 */
  compare_on?: "percentile" | null;
  /** table 布局专用 */
  rows?: CompareTableRow[];
  /** matrix 布局专用 */
  labels?: string[];
  cells?: (number | null)[][];
  /** 块级降级原因（缺数时显示，不拖垮整页） */
  reason?: string | null;
  /** 块级口径，必填（可为空数组）；页面展示在块标题下 */
  caveats: string[];
}

export interface CompareResult {
  kind: CompareKind;
  as_of?: string | null;
  limits: CompareLimits;
  columns: CompareColumn[];
  basis: CompareBasis;
  trend: CompareTrend;
  blocks: CompareBlock[];
  /** 全局口径，必填（可为空数组），必展示 */
  caveats: string[];
  sources?: string[];
  disclaimer?: string;
  scope?: string;
  /** 本轮派发后台回填的列 key（#4305）：这些列的缺数格显示骨架屏并局部轮询，
   *  出数后随下次响应消失；字段缺省（旧后端）= 无轮询 */
  pending_keys?: string[];
}

export interface CompareTrendDelta {
  kind: CompareKind;
  range: CompareRange;
  trend: CompareTrend;
  caveat: string | null;
}

export function getProductCompare(params: {
  type: CompareKind;
  symbols: string[];
  range?: CompareRange;
  ledger_id?: string | number;
  portfolio_id?: string | number;
}) {
  return http.request<ApiResponse<CompareResult>>(
    "get",
    "/api/products/compare/",
    { params }
  );
}

/** 切区间只拉走势：不重建指标表、不整页换骨架 */
export function getProductCompareTrend(params: {
  type: CompareKind;
  symbols: string[];
  range: CompareRange;
}) {
  return http.request<ApiResponse<CompareTrendDelta>>(
    "get",
    "/api/products/compare/trend/",
    { params }
  );
}
