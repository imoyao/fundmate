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

/**
 * 目录响应的形状守卫（#3939）。
 *
 * 为什么必须有：`load()` 此前把响应体**原样**赋给 catalog（`catalog.value = res.data`），
 * 而下游 `AgentModelSelect` 是按「free / custom / free_quota 都必填」访问的
 * （`catalog?.free.models`）。TS 的类型断言只在编译期存在——异常信封会打穿它：
 * 本仓 e2e 的兜底桩正是 `{data: [], total: 0, message: ""}` ⇒ catalog 变成**数组**
 * ⇒ 渲染期 `undefined.models` 抛 TypeError，Vue 只 warn、输入区 DOM 冻结。
 *
 * 判据刻意只查「这四块在不在」而不是逐字段类型：本函数的职责是挡住**形状完全不对**
 * 的响应，字段级漂移交给后端契约与 TS。不合法 ⇒ 与「没拿到目录」等价
 * （选择回落到 DEFAULT_SELECTION，这是文件头就写明的降级设计）。
 */
function isModelsCatalog(value: unknown): value is AgentModelsCatalog {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const c = value as Partial<AgentModelsCatalog>;
  return (
    Array.isArray(c.free?.models) && Array.isArray(c.custom) && !!c.free_quota
  );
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
      if (seq !== loadSeq) return;
      if (isModelsCatalog(res.data)) {
        catalog.value = res.data;
        return;
      }
      // 形状非法（见 isModelsCatalog）：按「没拿到目录」处理，UI 回落系统默认
      catalog.value = null;
      loadError.value = "模型目录返回格式异常，已按系统默认展示";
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
