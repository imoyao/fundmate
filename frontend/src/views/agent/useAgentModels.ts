/**
 * 账本精灵模型目录与每轮选择的共享状态（输入区快捷选择 + AI 模型设置页）。
 *
 * 服务端是唯一真相源：selection 存在 user_preferences（键 agent-model-selection），
 * 前端只发 PUT /api/agent/model-selection/，成功后重拉目录——不本地缓存一份
 * 可能与云端分叉的选择。加载失败时降级为「系统默认」，不影响对话本身。
 */
import { computed, ref } from "vue";
import { ElMessage } from "element-plus";
import {
  getAgentModels,
  saveAgentModelSelection,
  type AgentModelSelection,
  type AgentModelSelectionPayload,
  type AgentModelsCatalog
} from "@/api/agentLlm";

const DEFAULT_SELECTION: AgentModelSelection = {
  kind: "system",
  label: "系统默认",
  model_id: "",
  config_id: null
};

export function extractLlmError(e: unknown, fallback: string): string {
  const err = e as {
    response?: { status?: number; data?: { message?: string } };
    message?: string;
  };
  const status = err?.response?.status;
  if (status && status >= 500) return "服务暂时不可用，请稍后重试";
  return err?.response?.data?.message || err?.message || fallback;
}

export function useAgentModels() {
  const catalog = ref<AgentModelsCatalog | null>(null);
  const loading = ref(false);
  const saving = ref(false);
  const loadError = ref("");
  let loadSeq = 0;

  const selection = computed<AgentModelSelection>(
    () => catalog.value?.selection ?? DEFAULT_SELECTION
  );
  const selectionError = computed(() => catalog.value?.selection_error ?? "");

  const currentLabel = computed(() => {
    const sel = selection.value;
    if (sel.label) return sel.label;
    if (sel.kind === "openrouter_free") return sel.model_id || "免费模型";
    if (sel.kind === "custom")
      return sel.config_id ? `自定义 #${sel.config_id}` : "自定义模型";
    return "系统默认";
  });

  async function load(): Promise<void> {
    const seq = ++loadSeq;
    loading.value = true;
    loadError.value = "";
    try {
      const res = await getAgentModels();
      if (seq === loadSeq) catalog.value = res.data;
    } catch (e) {
      if (seq === loadSeq)
        loadError.value = extractLlmError(e, "模型目录加载失败");
    } finally {
      if (seq === loadSeq) loading.value = false;
    }
  }

  async function select(
    payload: AgentModelSelectionPayload,
    options?: { silent?: boolean }
  ): Promise<boolean> {
    if (saving.value) return false;
    saving.value = true;
    try {
      await saveAgentModelSelection(payload);
      await load();
      if (!options?.silent) ElMessage.success("已切换本轮使用的模型");
      return true;
    } catch (e) {
      ElMessage.error(extractLlmError(e, "切换模型失败，请稍后重试"));
      return false;
    } finally {
      saving.value = false;
    }
  }

  return {
    catalog,
    loading,
    saving,
    loadError,
    selection,
    selectionError,
    currentLabel,
    load,
    select
  };
}
