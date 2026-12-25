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

export interface ByoStorageStatus {
  configured: boolean;
  provider: string | null;
  endpoint_url: string;
  bucket: string;
  region: string;
  access_key_masked?: string;
  key_version?: number;
}

export interface CreateMaterialPayload {
  subjectKey: string;
  title: string;
  visibility: "private" | "public";
  storageBackend: "default" | "byo";
  sourceType: string;
  url?: string | null;
  site?: string | null;
  content?: string;
  note?: string;
  file?: File | null;
  mime?: string;
}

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

/** 增加线索：原件按 storage_backend 单目标写入，AI 摘要由服务端异步整理，不在这里写判断 */
export function createResearchMaterial(payload: CreateMaterialPayload) {
  const form = new FormData();
  form.append("subject_key", payload.subjectKey);
  form.append("title", payload.title);
  form.append("visibility", payload.visibility);
  form.append("storage_backend", payload.storageBackend);
  form.append("source_type", payload.sourceType);
  form.append("content", payload.content || "");
  form.append("note", payload.note || "");
  if (payload.url) form.append("url", payload.url);
  if (payload.site) form.append("site", payload.site);

  const fallbackName = payload.url ? "网页链接.txt" : "线索正文.txt";
  const file =
    payload.file ||
    new File([payload.content || payload.url || ""], fallbackName, {
      type: payload.mime || "text/plain"
    });
  form.append("file", file, file.name);
  form.append("mime", payload.mime || file.type || "text/plain");

  return http.request<ApiResponse<ResearchMaterialItem>>(
    "post",
    "/api/research/materials/",
    {
      data: form,
      headers: { "Content-Type": "multipart/form-data" },
      timeout: 60000
    }
  );
}

/** 记一次复盘：仅用户写结论与依据，append-only */
export function createResearchSnapshot(payload: {
  subjectKey: string;
  title: string;
  body: string;
  occurredAt: string;
  direction: "bull" | "watch" | "avoid" | "open";
  linkedMaterialIds: number[];
  isCurrent: boolean;
}) {
  return http.request<ApiResponse<ResearchSnapshotItem>>(
    "post",
    "/api/research/snapshots/",
    {
      data: {
        subject_key: payload.subjectKey,
        title: payload.title,
        body: payload.body,
        occurred_at: payload.occurredAt,
        direction: payload.direction,
        kind: "judgment",
        linked_material_ids: payload.linkedMaterialIds,
        is_current: payload.isCurrent
      }
    }
  );
}

export function getByoStorage() {
  return http.request<ApiResponse<ByoStorageStatus>>(
    "get",
    "/api/storage/byo/"
  );
}

export function configureByoStorage(payload: {
  endpoint_url: string;
  bucket: string;
  access_key_id: string;
  secret_access_key: string;
  provider?: string;
}) {
  return http.request<ApiResponse<ByoStorageStatus>>(
    "post",
    "/api/storage/byo/",
    { data: payload }
  );
}
