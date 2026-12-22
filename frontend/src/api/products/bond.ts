// frontend/src/api/products/bond.ts
// 可转债资料聚合（#1875 · 详情页「条款与强赎」卡 + 「下修历史」表）
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

/**
 * 可转债资料聚合结果（#1875 · `GET /api/products/bond-profile/`）。
 *
 * 字段缺失一律 null，前端降级「—」（设计 §6 诚实降级，不编 0）。
 *
 * **两个字段刻意不存在**：`put_convert_price`（回售触发价）与 `change_pct`
 * （当日涨跌幅）——它们有列无写入源（全仓 grep 只有模型定义），下发只会恒为
 * null，页面上是一排没有意义的「—」。类型上也不给，免得有人照着写。
 */
export interface BondAdjustRow {
  /** 股东大会日（下修决议日）YYYY-MM-DD */
  shareholder_meeting_date: string | null;
  /** 下修前转股价（元） */
  convert_price_before: number | null;
  /** 下修后转股价（元） */
  convert_price_after: number | null;
  /** 该次下修的底价（元，随每股净资产变化，逐事件记录） */
  adjust_floor_price: number | null;
  /** 新转股价生效日 YYYY-MM-DD（可被公告顺延） */
  effective_date: string | null;
}

/**
 * 下修历史回填状态（D68 的已知限制 → #1875 解开）。
 *
 * `null` = **未回填**（job 从没抓过这只债，可能有下修史只是没取）；
 * `no_records` / `no_adjust` = **确无下修**；`with_records` = 有记录；
 * `failed` = 抓取失败（结论不可信，**不是**「没有」）。
 */
export type BondAdjustCoverage =
  "with_records" | "no_records" | "no_adjust" | "failed";

export interface BondAdjustBlock {
  /** 按股东大会日**倒序**；无记录时是空数组（不是 null） */
  rows: BondAdjustRow[];
  coverage: BondAdjustCoverage | null;
  /** 最近一次抓取时间（ISO） */
  checked_at: string | null;
}

/** 区间行情统计（与 `/stock-profile/` 同源同口径：60 个交易日） */
export interface BondQuoteStats {
  quote_date: string | null;
  close: number | null;
  high: number | null;
  low: number | null;
  change_pct: number | null;
  prev_close: number | null;
  change_amount: number | null;
  day_change_pct: number | null;
  trading_days: number;
  source: string;
}

export interface BondProfileResult {
  name: string | null;
  /** 正股 */
  stock_symbol: string | null;
  stock_name: string | null;
  /** 转债现价（条款快照） */
  price: number | null;
  /** 转股价 / 转股价值 / 转股溢价率(%) */
  convert_price: number | null;
  convert_value: number | null;
  premium_rate: number | null;
  /** 强赎触发价 / 触发比(%) / 计数（已达 / 需达标） */
  force_redeem_price: number | null;
  redeem_trigger_ratio: number | null;
  redeem_count: number | null;
  redeem_required: number | null;
  /** 强赎状态（已公告强赎 / 公告要强赎 / 公告不强赎 / 已满足强赎条件） */
  redeem_status: string | null;
  /** 强赎条款原文 */
  redeem_clause: string | null;
  /** 信用评级 / 到期日 / 发行规模 / 剩余规模（亿元） */
  rating: string | null;
  maturity_date: string | null;
  issue_size: number | null;
  remain_size: number | null;
  /** 正股市净率 PB / 到期税前收益 YTM(%) */
  stock_pb: number | null;
  ytm: number | null;
  /** 区间行情统计窗口（交易日条数） */
  window_days: number;
  /** 口径说明（前复权收盘价 / 未复权高低） */
  basis: string;
  quote: BondQuoteStats;
  adjust: BondAdjustBlock;
}

/**
 * 取可转债资料聚合（详情页「条款与强赎」卡 + 「下修历史」表）。
 *
 * 一次取完条款快照 + 下修历史 + 区间行情，前端不拼第二次请求。
 * 404 = 条款快照未收录；编码非法 400；缺数据字段为 null（前端「—」）。
 */
export function getBondProfile(symbol: string) {
  return http.request<ApiResponse<BondProfileResult>>(
    "get",
    "/api/products/bond-profile/",
    { params: { symbol } }
  );
}
