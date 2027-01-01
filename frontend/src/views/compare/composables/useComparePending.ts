/**
 * 对比页「准备中」局部轮询（#4305）。
 *
 * 服务端对缺快照的标的派发后台回填（缺则现算落快照 / 评分懒加载），并在信封
 * `pending_keys` 里列出本轮派发的列 key。前端职责只有三件事：
 * 1. 骨架屏占位（由 CompareBlockCard 按 pendingIndices 渲染）；
 * 2. 超时降级：PREPARING_TIMEOUT_MS 后缺数格从骨架屏换成提示语，不死骨架；
 * 3. 局部轮询：每 PENDING_POLL_INTERVAL_MS 静默重拉一次对比接口、原位替换 result
 *    （不整页刷新、不打断阅读），pending 清空或到 PENDING_POLL_MAX 次即停。
 *
 * 兜底：旧后端没有 `pending_keys` 字段 → 全程空转零请求；组件卸载/换标的/换品类
 * 一律 `stop()` 清定时器。
 */
import { onBeforeUnmount, ref } from "vue";
import {
  PENDING_POLL_INTERVAL_MS,
  PENDING_POLL_MAX,
  PREPARING_TIMEOUT_MS
} from "../compareModel";
import type { CompareResult } from "@/api/products/compare";

export function useComparePending(
  refresh: () => Promise<CompareResult | null>
) {
  /** 本轮派发回填的列 key（随每次响应刷新） */
  const pendingKeys = ref<string[]>([]);
  /** 骨架屏是否已超时降级为提示语 */
  const preparingTimedOut = ref(false);

  let pollTimer: ReturnType<typeof setTimeout> | null = null;
  let timeoutTimer: ReturnType<typeof setTimeout> | null = null;
  let attempts = 0;
  let stopped = true;

  function clearTimers() {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
    if (timeoutTimer) {
      clearTimeout(timeoutTimer);
      timeoutTimer = null;
    }
  }

  function stop() {
    stopped = true;
    clearTimers();
    pendingKeys.value = [];
    preparingTimedOut.value = false;
  }

  async function pollOnce() {
    if (stopped) return;
    const result = await refresh();
    if (stopped) return;
    // 响应里 pending 清空（或字段消失）→ 数据已就绪，收工
    if (!result?.pending_keys?.length) {
      stop();
      return;
    }
    pendingKeys.value = result.pending_keys;
    if (attempts >= PENDING_POLL_MAX) {
      // 拉满仍缺：停轮询，缺数格保持超时提示态（诚实空态，不打死循环）
      stop();
      return;
    }
    attempts += 1;
    pollTimer = setTimeout(() => void pollOnce(), PENDING_POLL_INTERVAL_MS);
  }

  /** 每次拿到新响应时同步：有 pending 才起轮询与超时计时 */
  function sync(result: CompareResult | null) {
    stop();
    const keys = result?.pending_keys ?? [];
    if (!keys.length) return;
    stopped = false;
    attempts = 1;
    pendingKeys.value = keys;
    // 超时降级：一次性计时，到点只换文案，轮询照常
    timeoutTimer = setTimeout(() => {
      preparingTimedOut.value = true;
    }, PREPARING_TIMEOUT_MS);
    pollTimer = setTimeout(() => void pollOnce(), PENDING_POLL_INTERVAL_MS);
  }

  onBeforeUnmount(stop);

  return { pendingKeys, preparingTimedOut, sync, stop };
}
