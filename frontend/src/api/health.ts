// 健康检查接口客户端（#1720）：`GET /api/health` 的响应体。
//
// ⚠️ 本接口**不使用** `{data, message}` 信封（与 assets/positions 等业务接口不同）：
// 它是运维探活端点（探活工具普遍按 `/health` 调用、只认顶层 `status`），
// 与尾斜杠一样属 `conventions.md` 的明文例外（D28）。故这里直接以 `HealthData`
// 标注响应体——**写成 `ApiResponse<HealthData>` 会让人以为要读 `res.data`，
// 而实际 `res.data` 恒为 undefined，页面永远停在骨架屏（#1802 的根因）**。
import { http } from "@/utils/http";

export type ComponentStatus =
  "ok" | "healthy" | "degraded" | "unhealthy" | "disabled" | string;

export interface ComponentHealth {
  status: ComponentStatus;
  message?: string;
  [key: string]: unknown;
}

export interface DatabaseHealth extends ComponentHealth {
  dialect?: string;
}

export interface SchedulerHealth extends ComponentHealth {
  enabled: boolean;
  last_success_run: string | null;
}

export interface LlmHealth extends ComponentHealth {
  configured: boolean;
  provider?: string;
  model?: string;
  endpoint?: string;
}

export interface DataFetchJobHealth {
  job_name: string;
  status: string;
  last_failed_at: string;
  failures_24h: number;
}

export interface DataFetchHealth extends ComponentHealth {
  window_hours: number;
  failed_jobs: DataFetchJobHealth[];
  recovered_jobs: Array<{ job_name: string; failures_24h: number }>;
  stale_jobs: Array<{ job_name: string; last_success_at: string }>;
}

/** 投顾组合里「数据停更」的那一只 */
export interface AdvisorStalePortfolio {
  code: string;
  name: string | null;
  platform: string;
  /** 净值/快照最新日期 */
  nav_date: string | null;
  /** 净值序列最后一条的日期（用于区分「净值本身滞后」与「整个序列停更」） */
  nav_series_latest: string | null;
  last_data_date: string | null;
  /** 最近数据日期距参考日期的天数 */
  lag_days: number;
}

/**
 * 投顾组合数据新鲜度（后端并行实现，字段以后端为准）。
 *
 * `status` 取值 `healthy` / `degraded` / `unknown`；旧后端或响应不完整时整个
 * `advisor_data` 可能缺失，消费方须按 `unknown` 兜底，不得当成正常。
 */
export interface AdvisorDataHealth extends ComponentHealth {
  status: "healthy" | "degraded" | "unknown" | string;
  reference_date: string | null;
  checked_portfolios: number;
  stale_portfolios: AdvisorStalePortfolio[];
  stale_days: number;
  message?: string;
}

export interface HealthData {
  status: "ok" | "degraded" | string;
  message: string;
  components: {
    database: DatabaseHealth;
    scheduler: SchedulerHealth;
    llm: LlmHealth;
    data_fetch: DataFetchHealth;
    /** 可选：旧后端不返回该字段 */
    advisor_data?: AdvisorDataHealth;
  };
}

export const getHealth = () => {
  return http.request<HealthData>("get", "/api/health");
};
