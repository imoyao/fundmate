import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * 详情页区块「准备中」局部轮询（#4313）行为判据。
 *
 * 本仓 vitest 跑在 node 环境（无 @vue/test-utils），组件挂载交给 e2e；这里直接
 * 调 composable，并把 onBeforeUnmount 换成可断言的 spy——「卸载即停」的接线判据
 * 由该 spy 的注册参数验证，行为判据（节流 / 封顶 / 收敛 / 超时降级）用假计时器跑。
 */
const onBeforeUnmountSpy = vi.fn();

vi.mock("vue", async importOriginal => {
  const actual = await importOriginal<typeof import("vue")>();
  return { ...actual, onBeforeUnmount: onBeforeUnmountSpy };
});

const {
  PENDING_POLL_INTERVAL_MS,
  PENDING_POLL_MAX,
  PREPARING_TIMEOUT_MS,
  useSectionPending
} = await import("../useSectionPending");

describe("useSectionPending：详情页「准备中」局部轮询（#4313）", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    onBeforeUnmountSpy.mockClear();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("注册了 onBeforeUnmount 清理（卸载即停的接线判据）", () => {
    const inst = useSectionPending(async () => false);
    expect(onBeforeUnmountSpy).toHaveBeenCalledTimes(1);
    expect(typeof onBeforeUnmountSpy.mock.calls[0][0]).toBe("function");
    // 手动触发卸载钩子：停轮询、清 pending（宿主组件真实卸载会调它）
    const unmountHook = onBeforeUnmountSpy.mock.calls[0][0] as () => void;
    inst.pending.value = true;
    inst.preparingTimedOut.value = true;
    unmountHook();
    expect(inst.pending.value).toBe(false);
    expect(inst.preparingTimedOut.value).toBe(false);
    inst.stop();
  });

  it("sync(false)：不进轮询、零请求（旧后端无 nav_pending 全程空转）", () => {
    const refresh = vi.fn(async () => false);
    const { pending, sync, stop } = useSectionPending(refresh);
    sync(false);
    vi.advanceTimersByTime(PENDING_POLL_INTERVAL_MS * (PENDING_POLL_MAX + 2));
    expect(refresh).not.toHaveBeenCalled();
    expect(pending.value).toBe(false);
    stop();
  });

  it("sync(true)：立即占位，按 4s 节奏静默重拉且 pending 随响应刷新", async () => {
    let stillPending = true;
    const refresh = vi.fn(async () => stillPending);
    const { pending, sync, stop } = useSectionPending(refresh);
    sync(true);
    expect(pending.value).toBe(true);
    expect(refresh).not.toHaveBeenCalled(); // 首个响应已到手，不立刻重拉

    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(pending.value).toBe(true);

    stillPending = false; // 回补完成 → 下一次轮询收工
    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    expect(refresh).toHaveBeenCalledTimes(2);
    expect(pending.value).toBe(false);
    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS * 3);
    expect(refresh).toHaveBeenCalledTimes(2); // 已停，不打死循环
    stop();
  });

  it("封顶：拉满 PENDING_POLL_MAX 次仍缺 → 停轮询，保持超时提示态", async () => {
    const refresh = vi.fn(async () => true);
    const { pending, preparingTimedOut, sync, stop } =
      useSectionPending(refresh);
    sync(true);
    for (let i = 0; i < PENDING_POLL_MAX; i++) {
      await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    }
    expect(refresh).toHaveBeenCalledTimes(PENDING_POLL_MAX);
    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS * 3);
    expect(refresh).toHaveBeenCalledTimes(PENDING_POLL_MAX);
    // 封顶即 stop：pending 与超时态一并复位 → 组件回落「暂无」诚实空态（不闪烁回骨架）
    expect(pending.value).toBe(false);
    expect(preparingTimedOut.value).toBe(false);
    stop();
  });

  it("超时降级：8s 后 preparingTimedOut 置位（轮询不受影响）", async () => {
    const refresh = vi.fn(async () => true);
    const { preparingTimedOut, sync, stop } = useSectionPending(refresh);
    sync(true);
    expect(preparingTimedOut.value).toBe(false);
    await vi.advanceTimersByTimeAsync(PREPARING_TIMEOUT_MS);
    expect(preparingTimedOut.value).toBe(true);
    expect(refresh).toHaveBeenCalled(); // 换文案不停轮询
    stop();
  });

  it("换标的：再次 sync 作废旧轮询节奏并重新计时", async () => {
    const refresh = vi.fn(async () => true);
    const { sync, stop } = useSectionPending(refresh);
    sync(true);
    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    const first = refresh.mock.calls.length;
    sync(true); // 换标的（stop 旧节奏 + 重新计时，第一拍在整 4s）
    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    expect(refresh.mock.calls.length).toBe(first + 1); // 新周期第一拍
    stop();
  });
});
