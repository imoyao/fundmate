// frontend/src/api/products/industryProfile.ts
// 标的行业背景（详情页「市场背景」卡 · 形态二）：只取申万一级归属，拥挤度另走温度接口
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

/** 单项行业分布；industry_code 是裸六位申万码，与拥挤度 item_code 同构 */
export interface IndustryProfileItem {
  industry_code: string;
  industry_name: string;
  constituent_count: number;
  share_pct: number | null;
}

/**
 * 后端 services/product_industry_profile.py 出参。
 * basis=direct（股票/ETF 直查 sw1）或 index_constituents（指数按成分股聚合）。
 */
export interface IndustryProfile {
  symbol: string;
  asset_type: string;
  scheme: string;
  basis: "direct" | "index_constituents";
  industries: IndustryProfileItem[];
  primary: IndustryProfileItem | null;
  coverage: { mapped: number; total: number };
  effective_date: string | null;
  /** 指数特有：按成分股只数统计，非指数官方行业权重 */
  note: string | null;
}

export interface IndustryProfileParams {
  symbol: string;
  asset_type?: string;
}

/**
 * 取标的的申万一级行业背景。
 * 无映射 / 指数无成分数据时后端回 data: null（不是 404），前端据此渲染空态。
 */
export function getIndustryProfile(params: IndustryProfileParams) {
  return http.request<ApiResponse<IndustryProfile | null>>(
    "get",
    "/api/products/industry-profile/",
    { params }
  );
}
