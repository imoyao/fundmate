import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

/**
 * 国家队信号订阅（登录后家庭级配置）。
 *
 * 对齐后端 `domains/national_team/signal_views.py`：
 * - GET/PUT `/api/nt-signal/subscription/`；
 * - 档位 P1 极端(|z|≥6) / P2 异动(3~6)；方向 buy 护盘 / sell 减持；
 * - category_ids 空数组 = 全部核心类（is_watch=False）。
 */

export type NtSignalLevel = "P1" | "P2";
export type NtSignalDirection = "buy" | "sell";

export interface NtSignalSubscription {
  is_enabled: boolean;
  levels: NtSignalLevel[];
  directions: NtSignalDirection[];
  category_ids: string[];
  is_customized: boolean;
}

export interface NtSignalSubscriptionPayload {
  is_enabled: boolean;
  levels: NtSignalLevel[];
  directions: NtSignalDirection[];
  category_ids: string[];
}

export function getNtSignalSubscription() {
  return http.request<ApiResponse<NtSignalSubscription>>(
    "get",
    "/api/nt-signal/subscription/"
  );
}

export function updateNtSignalSubscription(data: NtSignalSubscriptionPayload) {
  return http.request<ApiResponse<NtSignalSubscription>>(
    "put",
    "/api/nt-signal/subscription/",
    { data }
  );
}

/**
 * 探市概览锚点卡摘要（GET `/api/nt-signal/overview/`，免登录）。
 * 后端只读磁盘缓存（不回源第三方），缓存缺失返回 data=null → 前端渲染空态。
 */
export interface NtSignalOverview {
  /** 信号日（T+1 最新交易日，YYYY-MM-DD） */
  signal_date: string;
  /** 该日 |z| 最大的核心类别（不限阈值，|z|<3 由前端结论行区分）；无有效数据为 null */
  top_mover: {
    category: string;
    name: string;
    direction: NtSignalDirection;
    z: number;
  } | null;
  /** top_mover 的档位（P1 极端 / P2 异动）；未及异动阈值为 null */
  max_level: NtSignalLevel | null;
}

export function getNtSignalOverview() {
  return http.request<ApiResponse<NtSignalOverview | null>>(
    "get",
    "/api/nt-signal/overview/"
  );
}
