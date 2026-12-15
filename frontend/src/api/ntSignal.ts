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
