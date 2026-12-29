// frontend/src/views/manager/composables/useManagerReportLoader.ts
/**
 * 报告页数据加载（#4150 异步任务接线修正）。
 *
 * 事实层（深度分析 + 图表序列）与判断层叙事**解耦**：
 * - 事实层（deep / series）就绪即结束 loading、渲染报告；
 * - 叙事任务在事实层落地后再发起、后台轮询补齐，绝不参与报告主体的 Promise.allSettled。
 *
 * 为什么必须解耦（2026-12-27 实测）：冷启动 LLM 生成实测耗时 305s（单次 60s 超时 +
 * 重试），旧实现把 `waitForManagerNarrative` 与事实层一起 `Promise.allSettled`，
 * 整个页面一直停在「正在计算…」，`useManagerReportTask` 头注释承诺的「期间照常渲染
 * 确定性事实层」没有兑现。另：先等事实层再起任务，可复用刚写入的事实缓存，避免
 * `enqueue` 再算一遍并向 `consume_first_analysis` 重复记一次用量。
 */
import { computed, onScopeDispose, ref, watch, type Ref } from "vue";
import {
  getManagerDeepAnalysis,
  getManagerSeries,
  type ManagerDeepAnalysisResult,
  type ManagerNarrativePayload,
  type ManagerReportTaskStatus,
  type ManagerSeriesResult
} from "@/api/products";
import {
  classifyProPanelFailure,
  isUsageLimitExceeded,
  type ProPanelFailure
} from "@/views/product/components/proEntitlement";
import { waitForManagerNarrative } from "./useManagerReportTask";

const ACTIVE_STAGES: ManagerReportTaskStatus[] = [
  "facts_ready",
  "enriching",
  "drafting",
  "qcing"
];

/** 从接口错误里取后端业务文案（配额耗尽 429 等）；拿不到返回 null 由调用方兜底文案。 */
function extractNarrativeError(err: unknown): string | null {
  const data = (
    err as { response?: { data?: { message?: unknown } } } | null | undefined
  )?.response?.data;
  return typeof data?.message === "string" && data.message
    ? data.message
    : null;
}

export function useManagerReportLoader(mgrCode: Ref<string>) {
  const report = ref<ManagerDeepAnalysisResult | null>(null);
  const series = ref<ManagerSeriesResult | null>(null);
  const narrative = ref<ManagerNarrativePayload | null>(null);
  const narrativeLabel = ref("AI 解释 · 待核对");
  const narrativeStage = ref<ManagerReportTaskStatus | null>(null);
  const narrativeError = ref<string | null>(null);
  const narrativePending = computed(
    () =>
      narrativeStage.value !== null &&
      ACTIVE_STAGES.includes(narrativeStage.value)
  );
  const loading = ref(false);
  const failure = ref<ProPanelFailure>("none");
  const quotaExceeded = ref(false);

  // 轮询取消：换经理 / 页面卸载时中止旧叙事任务轮询，避免后台空转 15 分钟并叠加请求
  let narrativeAbort: AbortController | null = null;
  let disposed = false;
  function stopNarrativePolling() {
    narrativeAbort?.abort();
    narrativeAbort = null;
  }

  async function load() {
    if (!mgrCode.value) return;
    stopNarrativePolling();
    const controller = new AbortController();
    narrativeAbort = controller;
    const code = mgrCode.value;
    loading.value = true;
    failure.value = "none";
    quotaExceeded.value = false;
    report.value = null;
    series.value = null;
    narrative.value = null;
    narrativeLabel.value = "AI 解释 · 待核对";
    narrativeStage.value = null;
    narrativeError.value = null;

    // 只等事实层：叙事不参与这里，避免整轮 LLM 把报告主体拖在「正在计算…」。
    const [deep, seq] = await Promise.allSettled([
      getManagerDeepAnalysis({ mgr_code: code }),
      getManagerSeries({ mgr_code: code })
    ]);
    if (code !== mgrCode.value) return;

    if (deep.status === "fulfilled") {
      report.value = deep.value.data;
    } else {
      failure.value = classifyProPanelFailure(deep.reason);
      quotaExceeded.value = isUsageLimitExceeded(deep.reason);
    }
    // 序列与叙事各自独立降级：结论拿到了就先读结论，叙事 QC 不过只渲染事实层
    series.value = seq.status === "fulfilled" ? seq.value.data : null;
    loading.value = false;

    if (deep.status !== "fulfilled" || disposed) return;
    const live = () => code === mgrCode.value && !controller.signal.aborted;
    void waitForManagerNarrative(
      { mgr_code: code },
      stage => {
        if (live()) narrativeStage.value = stage;
      },
      controller.signal
    )
      .then(outcome => {
        if (!live()) return;
        narrative.value = outcome.narrative;
        narrativeLabel.value = outcome.label;
        narrativeStage.value = outcome.stage;
        narrativeError.value = outcome.error;
      })
      .catch((err: unknown) => {
        if (!live()) return;
        narrativeStage.value = "failed";
        narrativeError.value = extractNarrativeError(err);
      });
  }

  watch(mgrCode, load, { immediate: true });
  onScopeDispose(() => {
    disposed = true;
    stopNarrativePolling();
  });

  return {
    report,
    series,
    narrative,
    narrativeLabel,
    narrativeStage,
    narrativeError,
    narrativePending,
    loading,
    failure,
    quotaExceeded
  };
}
