/**
 * 详情页区块「准备中」局部轮询（#4313，与 views/compare/useComparePending 同构）。
 *
 * 冷基金首访时后端对缺净值的标的派发后台回补，并在响应 `nav_pending` 里标记。
 * 前端职责只有三件事：
 * 1. 骨架屏占位（由区块组件渲染）；
 * 2. 超时降级：PREPARING_TIMEOUT_MS 后骨架屏换成提示语，不死骨架（轮询继续）；
 * 3. 局部轮询：每 PENDING_POLL_INTERVAL_MS **静默重拉本区块接口**、原位替换数据
 *    （不整页刷新、不打断阅读），pending 清空或到 PENDING_POLL_MAX 次即停。
 *
 * 兜底：旧后端没有 `nav_pending` 字段 → 全程空转零请求；组件卸载 / 换标的一律
 * `stop()` 清定时器。
 */
import { onBeforeUnmount, ref } from "vue";

export const PENDING_POLL_INTERVAL_MS = 4000;
export const PENDING_POLL_MAX = 6;
export const PREPARING_TIMEOUT_MS = 8000;

/**
 * @param refresh 静默重拉函数：返回**重拉后**的 pending 状态（false = 数据已就绪/确实没有）
 */
export function useSectionPending(refresh: () => Promise<boolean>) {
  /** 当前是否「准备中」（驱动骨架屏 / 提示语） */
  const pending = ref(false);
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
    pending.value = false;
    preparingTimedOut.value = false;
  }

  async function pollOnce() {
    if (stopped) return;
    const stillPending = await refresh();
    if (stopped) return;
    if (!stillPending || attempts >= PENDING_POLL_MAX) {
      // 数据已就绪（或拉满仍缺）：停轮询；拉满时保持超时提示态，诚实空态不打死循环
      stop();
      return;
    }
    attempts += 1;
    pollTimer = setTimeout(() => void pollOnce(), PENDING_POLL_INTERVAL_MS);
  }

  /** 每次拿到新响应时同步：pending 为真才起轮询与超时计时 */
  function sync(isPending: boolean) {
    stop();
    if (!isPending) return;
    stopped = false;
    attempts = 1;
    pending.value = true;
    // 超时降级：一次性计时，到点只换文案，轮询照常
    timeoutTimer = setTimeout(() => {
      preparingTimedOut.value = true;
    }, PREPARING_TIMEOUT_MS);
    pollTimer = setTimeout(() => void pollOnce(), PENDING_POLL_INTERVAL_MS);
  }

  onBeforeUnmount(stop);

  return { pending, preparingTimedOut, sync, stop };
}
