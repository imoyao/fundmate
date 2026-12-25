/**
 * 特别关注研究档案 API（#4069 / #4083 / #4084）。
 *
 * 权威接口在 `backend/app/domains/research/views.py`：
 * - `GET /api/research/archive/` 按 user_id 隔离聚合素材与 append-only 判断快照；
 *   不传 subject_key 时返回当前用户全部记录，前端据此派生「历史复盘档案」标的清单，
 *   因此移出特别关注后仍可回看，不需要额外的归档接口。
 */
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

export interface ResearchMaterialItem {
  id: number;
  user_id: number;
  subject_key: string;
  source_type: string;
  url: string | null;
  site: string | null;
  title: string;
  published_at: string | null;
  content: string;
  ai_summary: string;
  note: string;
  fetch_status: string;
  visibility: string;
  visibility_hint: string;
  storage_backend: string;
  blob_sha256: string;
  object_key: string;
  mime: string;
  size: number;
  created_at: string;
  original_status: "available" | "unavailable";
  original_hint: string;
  download_url: string | null;
}

export interface ResearchSnapshotItem {
  id: number;
  user_id: number;
  subject_key: string;
  occurred_at: string | null;
  kind: string;
  direction: "bull" | "watch" | "avoid" | "open";
  title: string;
  body: string;
  linked_material_ids: number[];
  is_current: boolean;
  created_at: string | null;
}

export interface ResearchArchiveResponse {
  materials: ResearchMaterialItem[];
  snapshots: ResearchSnapshotItem[];
  counts: {
    materials: number;
    snapshots: number;
    ai_summaries: number;
    notes: number;
    unavailable_originals: number;
  };
}

export function getResearchArchive(subjectKey?: string | null) {
  return http.request<ApiResponse<ResearchArchiveResponse>>(
    "get",
    "/api/research/archive/",
    { params: subjectKey ? { subject_key: subjectKey } : undefined }
  );
}
