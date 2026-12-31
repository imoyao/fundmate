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

/** 报告页文案：headings 为页头事实句，summaries 为判断收口，readers 为图表方法说明；与单文件 HTML 同源 */
export interface ReportCopy {
  headings: Record<string, string>;
  summaries: Record<string, string>;
  readers: Record<string, string>;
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
  report_copy?: ReportCopy;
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

/** LM 判断层输出（契约 v2，#4166）：七段结论骨架，每个判断挂 fact_refs 与证据锚点 */
export interface ManagerNarrativeBlock {
  text: string;
  fact_refs: string[];
}

export interface ManagerNarrativeSection extends ManagerNarrativeBlock {
  id: "verdict" | "return" | "drawdown" | "timing" | "source" | "review";
}

export interface ManagerNarrativeDimensionJudgement {
  key: string;
  label: string;
  scale: "core" | "satellite" | "watch";
  why_include: ManagerNarrativeBlock;
  why_limit: ManagerNarrativeBlock;
  when_adjust: ManagerNarrativeBlock;
}

export interface ManagerNarrativePayload {
  contract_version: string;
  prompt_version: string;
  mgr_code: string;
  legs: string;
  fact_fingerprint: string;
  thesis: ManagerNarrativeBlock;
  verdict: {
    manager_ability: ManagerNarrativeBlock;
    entry_timing: ManagerNarrativeBlock;
    overall: ManagerNarrativeBlock;
  };
  approach: {
    primary_direction: ManagerNarrativeBlock;
    rhythm: ManagerNarrativeBlock;
  };
  expectation: {
    return_range: ManagerNarrativeBlock;
    risk_range: ManagerNarrativeBlock;
  };
  dimension_judgements: ManagerNarrativeDimensionJudgement[];
  falsifiable_conditions: Array<{
    key: string;
    condition: string;
    invalidates: string;
    fact_refs: string[];
  }>;
  key_numbers: Array<{
    label: string;
    value: string;
    fact_refs: string[];
  }>;
  sections?: ManagerNarrativeSection[];
  representative_products?: {
    by_direction: Array<{
      direction: string;
      primary: { fund_code: string; reason: string; fact_refs: string[] };
      backup?: { fund_code: string; reason: string; fact_refs: string[] };
    }>;
    excluded: Array<{ fund_code: string; reason: string; fact_refs: string[] }>;
  } | null;
  caveats?: string[];
}

export interface ManagerNarrativeResult {
  status: "ok" | "degraded";
  cached: boolean;
  contract_version: string;
  prompt_version: string;
  fact_fingerprint: string;
  mgr_code: string;
  legs: string;
  audience: "public" | "private";
  label: string;
  narrative: ManagerNarrativePayload | null;
  message?: string;
  qc_violations?: string[];
}

/**
 * 生成或命中判断层叙事。QC 不过返回 `status='degraded'`，报告页据此只渲染事实层。
 * 与事实层同档付费门禁，独立 feature 配额，不挤占 OCR / 研究摘要。
 */
export function generateManagerNarrative(data: {
  mgr_code: string;
  legs?: string;
  audience?: "public" | "private";
  refresh?: boolean;
}) {
  return http.request<ApiResponse<ManagerNarrativeResult>>(
    "post",
    "/api/products/manager-narrative/",
    { data }
  );
}

/** 异步报告任务状态（#4150，设计稿 §5） */
export type ManagerReportTaskStatus =
  "facts_ready" | "enriching" | "drafting" | "qcing" | "ready" | "failed";

export interface ManagerReportTaskResult {
  task_id: number;
  status: ManagerReportTaskStatus;
  mgr_code: string;
  legs: string;
  fact_fingerprint: string;
  prompt_version: string;
  result: ManagerNarrativeResult | null;
  error: string | null;
  notified: boolean;
  reused: boolean;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

/** 创建或复用异步报告任务；缓存命中时直接返回 ready + 叙事 */
export function createManagerReportTask(data: {
  mgr_code: string;
  legs?: string;
  audience?: "public" | "private";
}) {
  return http.request<ApiResponse<ManagerReportTaskResult>>(
    "post",
    "/api/products/manager-report-tasks/",
    { data }
  );
}

/** 跨请求轮询任务状态 */
export function getManagerReportTask(params: {
  task_id?: number;
  mgr_code?: string;
  legs?: string;
}) {
  return http.request<ApiResponse<ManagerReportTaskResult>>(
    "get",
    "/api/products/manager-report-tasks/",
    { params }
  );
}

/**
 * 取零外链单文件 HTML 交付物（#4154，设计稿 §4）。
 * 携带鉴权头获取 Blob；同一文件经 `@media print` 派生 PDF 定稿。
 */
export function fetchManagerReportHtml(params: {
  mgr_code: string;
  legs?: string;
  audience?: "public" | "private";
  inline?: boolean;
}) {
  return http.request<Blob>("get", "/api/products/manager-report-html/", {
    params,
    responseType: "blob"
  });
}

/** 报告快照摘要（#4168）：只存轻量载荷与哈希，按需确定性重渲染 */
export interface ManagerReportSnapshot {
  id: number;
  user_id: number;
  family_id: number;
  mgr_code: string;
  legs: string;
  audience: "public" | "private";
  fact_fingerprint: string;
  prompt_version: string;
  contract_version: string;
  model_source: string;
  render_version: string;
  content_hash: string;
  summary: string;
  key_numbers: Record<string, string | number | null>;
  html_bytes: number;
  created_at: string | null;
  archived_media_id: string | null;
  archived_kb_id: string | null;
}

export interface ManagerReportConditionChange {
  key: string;
  label: string;
  previous: string | null;
  current: string;
  transition: string;
}

export interface ManagerReportNumberChange {
  key: string;
  label: string;
  previous: string | number | null;
  current: string | number | null;
  delta: number | null;
}

export interface ManagerReportPreviousComparison {
  first_generated: boolean;
  previous: {
    id: number;
    created_at: string | null;
    prompt_version: string;
    fact_fingerprint: string;
    summary: string;
  } | null;
  verdict_change: { changed: boolean; previous: string; current: string };
  condition_changes: ManagerReportConditionChange[];
  key_number_changes: ManagerReportNumberChange[];
  notice?: string;
}

/** 历史快照列表（新→旧） */
export function fetchManagerReportSnapshots(params: {
  mgr_code?: string;
  legs?: string;
  audience?: string;
  prompt_version?: string;
}) {
  return http.request<ApiResponse<ManagerReportSnapshot[]>>(
    "get",
    "/api/products/manager-report-snapshots/",
    { params }
  );
}

/** 多模型 / 多版本对照入口，按 prompt_version 分组 */
export function fetchManagerReportVersions(params: {
  mgr_code?: string;
  legs?: string;
  audience?: string;
}) {
  return http.request<
    ApiResponse<{
      versions: Record<string, ManagerReportSnapshot[]>;
      total: number;
    }>
  >("get", "/api/products/manager-report-snapshots/versions/", { params });
}

/** 单份快照详情 + 与上期对比 */
export function getManagerReportSnapshot(snapshotId: number) {
  return http.request<
    ApiResponse<{
      snapshot: ManagerReportSnapshot;
      previous_comparison: ManagerReportPreviousComparison;
    }>
  >("get", `/api/products/manager-report-snapshots/${snapshotId}/`);
}

/** 按需确定性重渲染历史快照为单文件 HTML */
export function fetchManagerReportSnapshotHtml(
  snapshotId: number,
  inline = false
) {
  return http.request<Blob>(
    "get",
    `/api/products/manager-report-snapshots/${snapshotId}/html/`,
    { params: { inline }, responseType: "blob" }
  );
}

/** 两份快照并列对照（不同 prompt_version / 模型来源） */
export function compareManagerReportSnapshots(leftId: number, rightId: number) {
  return http.request<
    ApiResponse<{
      left: ManagerReportSnapshot;
      right: ManagerReportSnapshot;
      same_mgr: boolean;
      same_prompt_version: boolean;
      diff: ManagerReportPreviousComparison;
    }>
  >("get", "/api/products/manager-report-snapshots/compare/", {
    params: { left_id: leftId, right_id: rightId }
  });
}

/** 显式勾选后归档到用户自选 IMA 目标库，绝不自动推送 */
export function archiveManagerReportSnapshotToIma(
  snapshotId: number,
  syncOptIn: boolean
) {
  return http.request<
    ApiResponse<{
      archived: boolean;
      reused: boolean;
      knowledge_base_id: string;
      media_id: string;
      file_name?: string;
    }>
  >(
    "post",
    `/api/products/manager-report-snapshots/${snapshotId}/archive-ima/`,
    {
      data: { sync_opt_in: syncOptIn }
    }
  );
}
