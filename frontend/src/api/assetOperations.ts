// src/api/assetOperations.ts
import { http } from "@/utils/http";
import type { ApiResponse } from "./types";

/**
 * 资产操作注册表目录（M29）。
 *
 * 后端唯一真相源：`backend/app/core/operation_specs.py`，按手动记账页视角的过滤在
 * `backend/app/core/operation_catalog.py`。手动记账页的操作列表 / 中文名 / 主副分组
 * 全部来自这里，前端不再维护操作数组（#4291）。
 */

/** 手动记账页的账户视角（后端 `operation_catalog.LEDGER_TYPES` 同源；bank 与 fund 共用一套） */
export type LedgerTypeKey = "stock" | "fund" | "bank";

/** 操作目录条目：只声明前端用到的字段，完整声明（inputs/derives/aliases/...）见后端注册表 */
export interface AssetOperation {
  /** canonical 操作码（如 `fund_subscribe` / `dividend_cash`） */
  code: string;
  /** 中文名（直接上界面，前端不再维护第二份映射） */
  label: string;
  /** 适用资产类别（stock / bond / fund / ...） */
  asset_classes: string[];
  /** 分组：primary 高频 / secondary 低频 / event 非流水事件 */
  group: "primary" | "secondary" | "event" | string;
  /** 是否可在「完整记账」页手动录入 */
  manual: boolean;
  /** 该操作出现在哪些手动记账页（`ledger_type` 视角，P3 起下发） */
  ledger_types?: string[];
}

export interface AssetOperationsPayload {
  operations: AssetOperation[];
  ledger_types?: string[];
}

const BASE_URL = "/api/meta/asset-operations/";

/**
 * 取操作目录：`GET /api/meta/asset-operations/?ledger_type=stock|fund|bank`。
 *
 * 不传 `ledger_type` 时返回全量（排查用）；页面按当前账户组传参，拿到的
 * `data.operations` 里再按 `manual === true` 筛手动操作。
 */
export function getAssetOperations(params?: { ledger_type?: LedgerTypeKey }) {
  return http.request<ApiResponse<AssetOperationsPayload>>("get", BASE_URL, {
    params
  });
}
