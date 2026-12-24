// src/api/blackhorse.ts
// 探市·黑马候选池：只读后端预计算缓存，前端不直连 fundfof。
import { http } from "@/utils/http";

/** 代表基金：任期回报口径由后端给出，前端只做展示，不自行折算。 */
export interface BlackhorseRepresentative {
  fund_code: string | null;
  fund_name: string | null;
  /** 小数，0.113 = 11.3%（任期年化回报，不是累计收益） */
  annualized_return: number | null;
  days_in_office: number | null;
  /** 近一年最大回撤绝对值（小数）；第三方源缺失为 null */
  max_drawdown_1y: number | null;
  /** 最新披露规模（亿元）；缺失为 null */
  latest_scale: number | null;
  /** 最新披露规模环比变化率；缺失为 null */
  scale_change_ratio: number | null;
  /** 客观关注标签；缺失或健康时为空数组 */
  health_flags: string[];
}

/** 华泰经理评分摘要（本地持久化快照；该经理未被评分时为 null，不造 0） */
export interface BlackhorseScoreBadge {
  provider: "htbr";
  /** 综合评分同类百分位（0~100，越高越靠前） */
  overall_percent: number;
  /** 评分数据截止日 */
  as_of: string | null;
}

export interface BlackhorseCandidate {
  manager_name: string;
  /** 经理业务编码（库内裸码，不带 MGR_ 前缀）；前端据此拼经理详情页 URL，缺失为 null */
  mgr_code: string | null;
  company_name: string;
  /** 管理规模（亿元），缺失为 null */
  sum_scale: number | null;
  /** 主信号：全任期年化回报中位数（小数） */
  median_annualized_return: number;
  /** 参与中位数计算的任期段数 */
  tenure_count: number;
  /** 可比任期中年化达到 8% 的占比；旧快照无此字段时为 null */
  passed_tenure_ratio: number | null;
  /** 华泰经理评分摘要（只读本地持久化快照；无评分时为 null） */
  score?: BlackhorseScoreBadge | null;
  representative: BlackhorseRepresentative;
}

export interface BlackhorseCandidatesData {
  as_of: string | null;
  stale: boolean;
  /** 有候选时为空串，无数据时为「暂无候选」——不靠猜空数组的含义 */
  empty_message: string;
  candidates: BlackhorseCandidate[];
}

export interface BlackhorseCandidatesResponse {
  data: BlackhorseCandidatesData;
  message: string;
}

export const getBlackhorseCandidates = () =>
  http.get<BlackhorseCandidatesResponse, unknown>(
    "/api/market/blackhorse-candidates/"
  );
