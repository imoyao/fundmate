// src/api/managerScoreBoard.ts
// 探市·经理评分榜：只读华泰经理评分（htbr）当前快照的只读装配，前端不筛选、不排序、不自算总分。
import { http } from "@/utils/http";

/** 7 个评分键（综合评价 + 6 个能力维度），与后端 HTBR_ASPECTS 同序 */
export type ManagerScoreKey =
  | "overall"
  | "profitability"
  | "stability"
  | "stock_selection"
  | "timing"
  | "risk_control"
  | "individual";

/** 行内 7 维同类百分位（0~100，越高越靠前）；该维度缺失为 null（不写 0） */
export interface ManagerScoreValues {
  overall: number | null;
  profitability: number | null;
  stability: number | null;
  stock_selection: number | null;
  timing: number | null;
  risk_control: number | null;
  individual: number | null;
}

export interface ManagerScoreRow {
  mgr_code: string;
  manager_name: string | null;
  company_name: string | null;
  as_of: string | null;
  scores: ManagerScoreValues;
  overall_rank: number | null;
  overall_peer_count: number | null;
}

export interface ManagerScoreBoard {
  key: string;
  title: string;
  description: string;
  /** 该维度达标真实人数（未被 limit 截断） */
  total: number;
  /** 按当前维度排序后截断到 limit 的行 */
  managers: ManagerScoreRow[];
}

export interface ManagerScoreBoardData {
  as_of: string | null;
  stale: boolean;
  threshold: number;
  total_scored: number;
  /** 有数据时为空串；无任何评分行时为「暂无经理评分数据」 */
  empty_message: string;
  boards: ManagerScoreBoard[];
}

export interface ManagerScoreBoardResponse {
  data: ManagerScoreBoardData;
  message: string;
}

export const getManagerScoreBoard = (limit?: number) =>
  http.get<ManagerScoreBoardResponse, { limit: number }>(
    "/api/market/manager-score-board/",
    limit === undefined ? undefined : { params: { limit } }
  );
