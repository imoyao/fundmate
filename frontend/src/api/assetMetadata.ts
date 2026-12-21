import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

/**
 * 资产元数据（#3855）：标签 / 备注 / 分组 / 特别关注按**业务键**归属。
 *
 * 与自选行（`watchlist`）解耦：持仓没有自选行时也能写这些字段——这正是
 * 「停用持仓即自选」之后必须补上的能力。业务键四段由调用方给出
 * （`symbol / market / venue / asset_type`），后端按 `asset_identity` 归一。
 */

export interface AssetMetadataIdentity {
  symbol: string;
  market?: string;
  venue?: string;
  asset_type?: string | null;
}

export interface AssetMetadataPayload {
  symbol: string;
  market: string;
  venue: string;
  asset_type: string;
  favorite: boolean;
  favorite_at: string | null;
  is_pinned: boolean;
  pinned_at: string | null;
  add_reason: string | null;
  notes: string | null;
  next_review_date: string | null;
  group_ids: number[];
  tag_ids: number[];
  /** 该标的是否已有元数据行（false = 还没写过，字段都是空值） */
  exists: boolean;
}

export interface AssetMetadataUpsertInput extends AssetMetadataIdentity {
  favorite?: boolean;
  is_pinned?: boolean;
  notes?: string | null;
  add_reason?: string | null;
  next_review_date?: string | null;
  /** 整组替换：传空数组即清空，不传则不动 */
  group_ids?: number[];
  tag_ids?: number[];
}

/** 按业务键写元数据（只改传入的字段；分组 / 标签整组替换） */
export function upsertAssetMetadata(data: AssetMetadataUpsertInput) {
  return http.request<ApiResponse<AssetMetadataPayload>>(
    "put",
    "/api/asset-metadata/",
    { data }
  );
}

/** 按代码批量读元数据（缺失的返回空结构，`exists=false`） */
export function getAssetMetadata(symbols: string[]) {
  return http.request<ApiResponse<{ items: AssetMetadataPayload[] }>>(
    "get",
    "/api/asset-metadata/",
    { params: { symbols: symbols.join(",") } }
  );
}
