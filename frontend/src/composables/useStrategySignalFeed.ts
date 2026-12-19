import { computed, ref } from "vue";
import {
  getEngineDiagnosis,
  getEngineStrategies,
  type DiagnosisItem,
  type EngineStrategyMeta
} from "@/api/strategyEngine";
import {
  toSignalFeedItems,
  type SignalFeedItem
} from "@/views/asset/strategy-config/components/strategySignalFeed";

/**
 * 策略信号 feed 的加载与三态（设计：`docs/design/strategy-diagnosis-in-notifications.md` §4）。
 *
 * 消息中心顶部 / 首页近期动态 / 产品详情共用。三条硬口径：
 *
 * 1. **失败不伪装成空**：`error=true` 时 `emptyKind` 恒为 `none`，调用方必须先判
 *    `loading` / `error`，否则「取不到」会被读成「没有信号」（AGENTS.md 同族）。
 * 2. **策略名是附加信息**：`getEngineStrategies()` 失败只让名称回退成 code，
 *    不得连累诊断结果——两次请求并行且独立结算。
 * 3. **不缓存**：信号是时点事实，每次进入页面重新取。
 */

export type SignalFeedEmptyKind = "none" | "no-holdings" | "no-signal";

export function useStrategySignalFeed(limit = 5) {
  const loading = ref(false);
  const error = ref(false);
  const raw = ref<DiagnosisItem[]>([]);
  const strategies = ref<EngineStrategyMeta[]>([]);

  const computedFeed = computed(() =>
    toSignalFeedItems(raw.value, strategies.value, limit)
  );
  const items = computed<SignalFeedItem[]>(() => computedFeed.value.items);
  const total = computed(() => computedFeed.value.total);

  const emptyKind = computed<SignalFeedEmptyKind>(() => {
    if (loading.value || error.value) return "none";
    if (raw.value.length === 0) return "no-holdings";
    if (items.value.length === 0) return "no-signal";
    return "none";
  });

  async function load(): Promise<void> {
    loading.value = true;
    error.value = false;
    const [diagnosis, metas] = await Promise.allSettled([
      getEngineDiagnosis(),
      getEngineStrategies()
    ]);

    if (diagnosis.status === "fulfilled") {
      raw.value = diagnosis.value.data?.items ?? [];
    } else {
      // 拿不到就是拿不到：清空列表并置 error，调用方据此渲染重试
      raw.value = [];
      error.value = true;
      console.debug("[signal-feed] 诊断加载失败", diagnosis.reason);
    }

    strategies.value =
      metas.status === "fulfilled" ? (metas.value.data ?? []) : [];
    if (metas.status === "rejected") {
      console.debug("[signal-feed] 策略名加载失败，回退 code", metas.reason);
    }

    loading.value = false;
  }

  return { loading, error, items, total, emptyKind, load };
}
