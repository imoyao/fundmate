// src/api/fundPool.ts
// 探市·基金池优选：消费见基行事公开榜单，前端只呈现、不自行计算。
import { http } from "@/utils/http";

/**
 * 榜单行。字段口径由上游榜单定义，frontend 按榜取用：
 * 同名 yield_value 在收益榜是收益率、在新高榜是天数、在情绪榜是分数，
 * 不能在这里统一按百分比解读。新增字段走索引签名透传。
 */
export interface FundPoolRow {
  fund_code?: string;
  fund_name?: string;
  rank?: number;
  rank_display?: string | number;
  rank_style?: string;
  is_top3?: boolean;
  count?: number;
  ranking_names?: string[];
  super_yield_1y?: number | null;
  super_yield_1m?: number | null;
  yield_value?: number | null;
  upi?: number | null;
  avg_percent?: number | null;
  yield_3?: number | null;
  yield_60?: number | null;
  ytd?: number | null;
  max_drawback?: number | null;
  abnormal_days?: number | null;
  nav_end?: number | null;
  /** P6-3 #4196 证据完备度：四项定期报告事实的已披露数，非投资评分 */
  evidence_completeness?: {
    covered: number;
    total: number;
    coverage: string;
    missing: string[];
    basis: string;
    reason: string | null;
  } | null;
  [key: string]: unknown;
}

/** 一个榜单：key 决定前端列配置，funds 是上游原始行，不做二次加工。 */
export interface FundPoolBoard {
  key: string;
  title: string;
  description: string;
  funds: FundPoolRow[];
}

export interface FundPoolData {
  /** 榜单净值日期（YYYY-MM-DD） */
  as_of: string;
  /** 读的是历史快照时为 true，前端需要标注数据日期 */
  stale: boolean;
  boards: FundPoolBoard[];
}

export interface FundPoolResponse {
  data: FundPoolData;
  message: string;
}

export const getFundPool = () =>
  http.get<FundPoolResponse, unknown>("/api/market/fund-pool/");
