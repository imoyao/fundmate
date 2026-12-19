// src/api/agentLlm.ts
// AI 模型设置（模型目录 / 每轮选择 / 自定义 BYOK 配置 / 探查测试）。
// 对齐后端 `app/domains/agent/llm_config_views.py`，尾斜杠。
// 所有响应只返回 Key 掩码；前端不保存、不回显明文 Key。

import { http } from "@/utils/http";

export type AgentModelSelectionKind = "system" | "openrouter_free" | "custom";

export type AgentModelSelection = {
  kind: AgentModelSelectionKind;
  label: string;
  model_id: string;
  config_id: number | null;
};

export type AgentFreeModel = {
  id: string;
  name: string;
  provider?: string;
  context_length?: number;
  supports_response_format?: boolean;
};

export type AgentFreeCatalog = {
  configured: boolean;
  models: AgentFreeModel[];
  updated_at: string | null;
  stale: boolean;
  available: boolean;
};

export type AgentLlmConfig = {
  id: number;
  name: string;
  base_url: string;
  model_id: string;
  api_key_masked: string;
  supports_response_format: boolean;
  created_at: string | null;
  updated_at: string | null;
};

export type AgentFreeQuota = {
  used: number;
  quota: number;
  remaining: number;
  period_date: string | null;
};

export type AgentModelsCatalog = {
  selection: AgentModelSelection;
  selection_error?: string | null;
  system: { kind: "system"; label: string };
  free: AgentFreeCatalog;
  custom: AgentLlmConfig[];
  free_quota: AgentFreeQuota;
};

export type AgentModelsCatalogResponse = {
  data: AgentModelsCatalog;
  message: string;
};

export type AgentModelSelectionPayload = {
  kind: AgentModelSelectionKind;
  model?: string;
  config_id?: number;
};

export type AgentModelSelectionResponse = {
  data: AgentModelSelection;
  message: string;
};

export type LlmConfigCreatePayload = {
  name: string;
  base_url: string;
  model_id: string;
  api_key: string;
  supports_response_format?: boolean;
};

export type LlmConfigUpdatePayload = {
  name?: string;
  base_url?: string;
  model_id?: string;
  api_key?: string;
  supports_response_format?: boolean;
};

export type LlmProbePayload = {
  base_url?: string;
  api_key?: string;
  config_id?: number;
};

export type LlmTestPayload = LlmProbePayload & {
  model_id?: string;
};

export type LlmTestResult = {
  ok: boolean;
  model?: string;
  reply?: string;
};

const BASE_URL = "/api/agent";

export function getAgentModels() {
  return http.request<AgentModelsCatalogResponse>(
    "get",
    `${BASE_URL}/models/`
  );
}

export function saveAgentModelSelection(payload: AgentModelSelectionPayload) {
  return http.request<AgentModelSelectionResponse>(
    "put",
    `${BASE_URL}/model-selection/`,
    { data: payload }
  );
}

export function listLlmConfigs() {
  return http.request<{ data: AgentLlmConfig[]; message: string }>(
    "get",
    `${BASE_URL}/llm-configs/`
  );
}

export function createLlmConfig(payload: LlmConfigCreatePayload) {
  return http.request<{ data: AgentLlmConfig; message: string }>(
    "post",
    `${BASE_URL}/llm-configs/`,
    { data: payload }
  );
}

export function updateLlmConfig(id: number, payload: LlmConfigUpdatePayload) {
  return http.request<{ data: AgentLlmConfig; message: string }>(
    "put",
    `${BASE_URL}/llm-configs/${id}/`,
    { data: payload }
  );
}

export function deleteLlmConfig(id: number) {
  return http.request<{
    data: { config_id: number; deleted: boolean };
    message: string;
  }>("delete", `${BASE_URL}/llm-configs/${id}/`);
}

const PROBE_TIMEOUT = 20000;

export function probeLlmModels(payload: LlmProbePayload) {
  return http.request<{
    data: { models: string[]; count: number };
    message: string;
  }>(
    "post",
    `${BASE_URL}/llm-configs/probe/`,
    { data: payload },
    { timeout: PROBE_TIMEOUT }
  );
}

export function testLlmConfig(payload: LlmTestPayload) {
  return http.request<{ data: LlmTestResult; message: string }>(
    "post",
    `${BASE_URL}/llm-configs/test/`,
    { data: payload },
    { timeout: PROBE_TIMEOUT }
  );
}
