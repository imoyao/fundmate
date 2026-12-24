// frontend/src/api/products/managerReport.ts
// 经理报告页的图表序列（#4056）。与 `manager.ts`（档案 / 重仓）分开：那份是「他是谁」，
// 这份是「报告页要画的线」。端点契约见 backend/docs/spec/api.md 与
// `services/manager/manager_report.py`。
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

/** 序列点：`[ISO 日期, 数值]`。后端已按日历抽稀，前端不再二次处理 */
export type SeriesPoint = [string, number];

/** 分年度收益（首末年在任职窗口边界被截断，`partial=true`） */
export interface ReportAnnualRow {
  year: number;
  fund: number;
  bench: number;
  excess: number;
  partial: boolean;
  days: number;
}

export interface ManagerSeriesResult {
  available: boolean;
  reason?: string;
  mgr_code?: string;
  name?: string;
  /** 报告主体基金（`_pick_subject` 选出的代表产品），不是「在管全部」 */
  subject_fund?: string;
  legs?: {
    key: string;
    label: string;
    market: string;
    small: string;
    growth: string;
    value: string;
    style_label: string;
    size_label: string;
    note: string;
    caliber_version: string;
  };
  window?: { start: string; end: string };
  benchmark?: { code: string; label?: string };
  /** 累计净值指数（首点 = 1） */
  nav?: SeriesPoint[];
  /** 基准累计指数（首点 = 1），与 `nav` 同起点、同抽稀节奏 */
  bench?: SeriesPoint[];
  /** 回撤曲线（负数百分比） */
  drawdown?: SeriesPoint[];
  /** 滚动 252 交易日累计超额（百分比） */
  rolling_excess?: SeriesPoint[];
  annual?: ReportAnnualRow[];
  points?: {
    nav: number;
    aligned: number;
    annual_years: number;
    dropped: number;
  };
  basis?: string;
}

/**
 * 取报告页图表序列。
 *
 * **不传 `refresh`**：本端点不缓存（序列是纯派生数据，每天随净值变），
 * 与深度分析那个「指纹缓存 + 强刷」的语义不同。
 */
export function getManagerSeries(params: { mgr_code: string; legs?: string }) {
  return http.request<ApiResponse<ManagerSeriesResult>>(
    "get",
    "/api/products/manager-series/",
    {
      params
    }
  );
}
