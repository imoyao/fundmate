/**
 * 基金对比抽屉「准备中」局部轮询（#4331，与 views/compare/useComparePending 同构）。
 *
 * 服务端对缺快照的基金派发后台回填（#4303），并在信封 `metrics_pending` 里列出本次
 * 派发的**整只基金代码**。前端职责只有三件事：
 * 1. 骨架屏占位（由 FundCompareDrawer 按 pendingIndices 渲染，pending 粒度是整列基金）；
 * 2. 超时降级：PREPARING_TIMEOUT_MS 后缺数格从骨架屏换成「准备中」文案，不死骨架；
 * 3. 局部轮询：每 PENDING_POLL_INTERVAL_MS 静默重拉基金对比接口、原位替换 data
 *    （不整页刷新、不打断阅读），pending 清空或到 PENDING_POLL_MAX 次即停。
 *
 * 兜底：旧后端没有 `metrics_pending` 字段 / 空数组 → 全程空转零请求；
 * 关闭抽屉 / 换基金对 / 组件卸载一律 `stop()` 清定时器并复位待准备态。
 */
import { onBeforeUnmount, ref } from "vue";

/** 骨架屏展示时长：超过后缺数格降级为提示语，轮询继续（不死骨架） */
export const PREPARING_TIMEOUT_MS = 8000;
/** 局部轮询节奏与上限：只重拉基金对比接口替换 data，不整页刷新 */
export const PENDING_POLL_INTERVAL_MS = 4000;
export const PENDING_POLL_MAX = 6;

export function useFundComparePending(
  /** 静默重拉函数：返回**重拉后**本次待准备的基金代码；null = 收工/取不到 */
  refresh: () => Promise<string[] | null>
) {
  /** 本轮派发回填的基金代码（随每次响应刷新） */
  const pendingCodes = ref<string[]>([]);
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
    pendingCodes.value = [];
    preparingTimedOut.value = false;
  }

  async function pollOnce() {
    if (stopped) return;
    const codes = await refresh();
    if (stopped) return;
    // 响应里 pending 清空（或字段消失、重拉失败返回 null）→ 数据已就绪，收工
    if (!codes?.length) {
      stop();
      return;
    }
    pendingCodes.value = codes;
    if (attempts >= PENDING_POLL_MAX) {
      // 拉满仍缺：停轮询，缺数格回落诚实空态（不打死循环）
      stop();
      return;
    }
    attempts += 1;
    pollTimer = setTimeout(() => void pollOnce(), PENDING_POLL_INTERVAL_MS);
  }

  /** 每次拿到新响应时同步：有 pending 才起轮询与超时计时（空数组/缺字段零请求空转） */
  function sync(codes: string[] | null | undefined) {
    stop();
    const list = codes ?? [];
    if (!list.length) return;
    stopped = false;
    attempts = 1;
    pendingCodes.value = list;
    // 超时降级：一次性计时，到点只换文案，轮询照常
    timeoutTimer = setTimeout(() => {
      preparingTimedOut.value = true;
    }, PREPARING_TIMEOUT_MS);
    pollTimer = setTimeout(() => void pollOnce(), PENDING_POLL_INTERVAL_MS);
  }

  onBeforeUnmount(stop);

  return { pendingCodes, preparingTimedOut, sync, stop };
}
