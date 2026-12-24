// frontend/src/api/products/compare.ts
// 统一产品对比端点（#1969）：行 × 列信封，基金 / 指数 / 基金经理共用一套渲染器。
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";
import type { CompareKind } from "@/composables/compareBasket";

export type CompareBasis = "absolute" | "percentile";
export type CompareVerdict = "best" | "close" | null;
export type CompareDirection = "higher" | "lower" | null;

export interface CompareColumn {
  key: string;
  name: string;
  code?: string;
  type_label?: string;
  badges?: string[];
  /** 给详情页跳转用的品类段（后端若下发则优先，否则按 kind 推导） */
  asset_type?: string;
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

export interface CompareTrend {
  windows?: string[];
  series: CompareTrendSeries[];
}

export interface CompareTableRow {
  key: string;
  label: string;
  unit?: string;
  direction?: CompareDirection;
  /** 单位提示（hover 问号），不进页面正文 */
  tip?: string;
  values: (number | string | null)[];
  /** 与 values 等长，服务端按权威方向表算，前端不重抄 */
  verdict?: CompareVerdict[];
}

export interface CompareBlock {
  key: string;
  title: string;
  layout: "table" | "matrix";
  rows?: CompareTableRow[];
  /** matrix 布局专用 */
  labels?: string[];
  cells?: (number | null)[][];
  /** 该块降级原因（缺数时显示，不拖垮整页） */
  reason?: string | null;
}

export interface CompareResult {
  kind: CompareKind;
  as_of?: string;
  columns: CompareColumn[];
  basis: CompareBasis;
  trend: CompareTrend | null;
  blocks: CompareBlock[];
  caveats?: string[];
  sources?: string[];
  limits?: { min: number; max: number; type: CompareKind };
  disclaimer?: string;
}

export function getProductCompare(params: {
  type: CompareKind;
  symbols: string[];
  range?: string;
  ledger_id?: string | number;
  portfolio_id?: string | number;
}) {
  return http.request<ApiResponse<CompareResult>>(
    "get",
    "/api/products/compare/",
    { params }
  );
}
