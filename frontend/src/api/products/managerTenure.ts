// frontend/src/api/products/managerTenure.ts
// 基金经理任期分段（#3719 · 净值走势图任期色带）。#2878 子域拆分，端点写在子域、barrel 只转发。
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

/** 色带中的一位经理（manager_code 解决重名，可能为空） */
export interface TenureManager {
  name: string;
  code: string | null;
  is_current: boolean;
}

/** 一段连续任期色带（后端按「每天谁在任」合并，共管段含多位经理） */
export interface TenureBand {
  /** 自然日 YYYY-MM-DD（区间起，闭） */
  start: string;
  /** 自然日 YYYY-MM-DD（区间末，闭） */
  end: string;
  managers: TenureManager[];
  is_co_managed: boolean;
  is_current: boolean;
}

/** 归一化任期段（tooltip 列出每段经理用） */
export interface TenureSegment {
  manager_name: string;
  manager_code: string | null;
  begin_date: string;
  end_date: string | null;
  is_current: boolean;
  days_in_office: number | null;
}

/** 任期查询结果。无数据时 segments / bands 皆空，调用方不叠加、不报错。 */
export interface ManagerTenureResult {
  fund_code: string;
  segments: TenureSegment[];
  bands: TenureBand[];
  /** local / fundfof / 空串（无数据） */
  source: string;
}

/**
 * 按基金代码取经理任期分段。start/end 为净值图当前时间轴（可选），把色带裁剪到可见窗口。
 * 本地优先、缺口按需取 fundfof；不可用时后端返回空段空带，前端静默降级。
 */
export function getManagerTenures(params: {
  symbol: string;
  start?: string;
  end?: string;
}) {
  return http.request<ApiResponse<ManagerTenureResult>>(
    "get",
    "/api/products/manager-tenures/",
    { params }
  );
}
