/**
 * 对话中浮现能力（#3744）：输入时按触发词实时浮现最相关的能力。
 *
 * 设计纪律（与 #3743 一脉相承）：
 * - **纯匹配、不调模型**：复用 capabilityModel 的 relevance/topMatches，触发词命中
 *   优先、label 次之、hint 再次；每次输入都问模型太重也太慢，正则匹配足够。
 * - **不过度打扰**：上限 3 个、空输入 / 无关输入 / pending 都不浮现；150ms 防抖
 *   避免每次按键重排。
 * - **单一真源、零硬编码**：能力清单来自 useCapabilities（后端），本模块只做筛选。
 * - **去重**：同名（key）能力只浮现一次——后端聚合偶然重复时也不刷屏。
 *
 * 纯函数 `selectSuggestions` 单独导出供 vitest 直接钉住；composable 只负责 Vue
 * 响应式与防抖，不含可测规则。
 */
import { computed, onScopeDispose, ref, watch, type Ref } from "vue";
import type { AgentCapability } from "@/api/agent";
import { topMatches } from "./capabilityModel";

/** 浮现上限：主流 Agent 产品常用 2-3 个，3 个是上限不凑数。 */
export const SUGGESTION_LIMIT = 3;
/** 防抖毫秒：150ms 足够吞掉连续按键，又不让用户感到延迟。 */
export const SUGGESTION_DEBOUNCE_MS = 150;

/**
 * 纯函数：从能力清单里挑出与输入相关的前 N 个。
 * - 输入为空 / 全空白 → 空数组（不打扰）；
 * - 去重按 key（后端聚合偶发重复也不重复浮现）；
 * - 复用 topMatches 的相关度排序（触发词 > label > hint，同分保持清单原序）。
 */
export function selectSuggestions(
  capabilities: readonly AgentCapability[],
  input: string,
  limit: number = SUGGESTION_LIMIT
): AgentCapability[] {
  if (!input || !input.trim()) return [];
  const matched = topMatches(capabilities, input, Math.max(limit, 0));
  const seen = new Set<string>();
  const out: AgentCapability[] = [];
  for (const cap of matched) {
    if (seen.has(cap.key)) continue;
    seen.add(cap.key);
    out.push(cap);
    if (out.length >= limit) break;
  }
  return out;
}

export interface CapabilitySuggestionsState {
  /** 当前应浮现的能力（已防抖、已去重、已限流）。 */
  suggestions: Ref<AgentCapability[]>;
}

/**
 * 输入时浮现能力：watch(input) 经防抖算出 suggestions。
 *
 * - pending 时清空：分析中不让浮现区干扰，且避免用户在新一轮输入里点到旧建议。
 * - 组件卸载时清 timer，防止卸载后回写。
 */
export function useCapabilitySuggestions(
  input: Ref<string>,
  capabilities: Ref<readonly AgentCapability[]>,
  pending: Ref<boolean>
): CapabilitySuggestionsState {
  const suggestions = ref<AgentCapability[]>([]);
  let timer: ReturnType<typeof setTimeout> | null = null;

  function clearTimer(): void {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  }

  function schedule(): void {
    clearTimer();
    if (pending.value) {
      suggestions.value = [];
      return;
    }
    timer = setTimeout(() => {
      timer = null;
      suggestions.value = selectSuggestions(capabilities.value, input.value);
    }, SUGGESTION_DEBOUNCE_MS);
  }

  watch([input, capabilities, pending], schedule, { flush: "post" });
  onScopeDispose(clearTimer);

  return {
    suggestions: computed(() => suggestions.value) as Ref<AgentCapability[]>
  };
}
