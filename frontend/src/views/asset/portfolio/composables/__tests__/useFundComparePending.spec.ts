import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * 基金对比抽屉「准备中」局部轮询（#4331）行为判据。
 *
 * 与对比页 #4305 的 `useComparePending.spec.ts` 同范式：本仓 vitest 跑在 node 环境
 * （无 @vue/test-utils），组件挂载交给 e2e；这里直接调 composable，并把
 * onBeforeUnmount 换成可断言的 spy——「关闭 / 卸载即停」的接线判据由该 spy 的注册参数
 * 验证，行为判据（节流 / 封顶 / 收敛 / 超时降级 / 换基金对重新计时）用假计时器跑。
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
  useFundComparePending
} = await import("../useFundComparePending");

describe("useFundComparePending：基金抽屉「准备中」局部轮询（#4331）", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    onBeforeUnmountSpy.mockClear();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("注册 onBeforeUnmount 清理：卸载即停、清 pending 并复位超时态", async () => {
    const refresh = vi.fn(async () => ["000002"]);
    const inst = useFundComparePending(refresh);
    expect(onBeforeUnmountSpy).toHaveBeenCalledTimes(1);
    expect(typeof onBeforeUnmountSpy.mock.calls[0][0]).toBe("function");

    inst.sync(["000002"]);
    expect(inst.pendingCodes.value).toEqual(["000002"]);

    const unmountHook = onBeforeUnmountSpy.mock.calls[0][0] as () => void;
    unmountHook();
    expect(inst.pendingCodes.value).toEqual([]);
    expect(inst.preparingTimedOut.value).toBe(false);

    // 卸载后定时器已清：不再重拉（不泄漏轮询）
    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS * 3);
    expect(refresh).not.toHaveBeenCalled();
    inst.stop();
  });

  it("旧后端兼容：sync(null) / sync(undefined) / 空数组 → 零请求空转", async () => {
    const refresh = vi.fn(async () => null);
    const { pendingCodes, sync, stop } = useFundComparePending(refresh);

    sync(null);
    sync(undefined);
    sync([]);
    await vi.advanceTimersByTimeAsync(
      PENDING_POLL_INTERVAL_MS * (PENDING_POLL_MAX + 2)
    );

    expect(refresh).not.toHaveBeenCalled();
    expect(pendingCodes.value).toEqual([]);
    stop();
  });

  it("sync(pending)：占位后按 4s 静默重拉，pending 随响应刷新、清空即停", async () => {
    let response: string[] | null = ["000002"];
    const refresh = vi.fn(async () => response);
    const { pendingCodes, preparingTimedOut, sync, stop } =
      useFundComparePending(refresh);

    sync(response);
    expect(pendingCodes.value).toEqual(["000002"]);
    expect(refresh).not.toHaveBeenCalled(); // 首个响应已到手，不立刻重拉

    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(pendingCodes.value).toEqual(["000002"]);

    // 第二轮响应换了待准备基金 → pendingCodes 跟着响应走
    response = ["000001"];
    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    expect(refresh).toHaveBeenCalledTimes(2);
    expect(pendingCodes.value).toEqual(["000001"]);

    // 第三轮回填完成（metrics_pending 清空）→ stop，超时态一并复位
    response = [];
    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    expect(refresh).toHaveBeenCalledTimes(3);
    expect(pendingCodes.value).toEqual([]);
    expect(preparingTimedOut.value).toBe(false);

    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS * 3);
    expect(refresh).toHaveBeenCalledTimes(3); // 已停，不打死亡循环
    stop();
  });

  it("封顶：拉满 PENDING_POLL_MAX 次仍缺 → 停轮询并复位（回落诚实空态）", async () => {
    const refresh = vi.fn(async () => ["000002"]);
    const { pendingCodes, preparingTimedOut, sync, stop } =
      useFundComparePending(refresh);

    sync(["000002"]);
    for (let i = 0; i < PENDING_POLL_MAX; i++) {
      await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    }
    expect(refresh).toHaveBeenCalledTimes(PENDING_POLL_MAX);

    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS * 3);
    expect(refresh).toHaveBeenCalledTimes(PENDING_POLL_MAX);
    expect(pendingCodes.value).toEqual([]);
    expect(preparingTimedOut.value).toBe(false);
    stop();
  });

  it("超时降级：8s 后 preparingTimedOut 置位，轮询继续不中断", async () => {
    const refresh = vi.fn(async () => ["000002"]);
    const { preparingTimedOut, sync, stop } = useFundComparePending(refresh);

    sync(["000002"]);
    expect(preparingTimedOut.value).toBe(false);

    await vi.advanceTimersByTimeAsync(PREPARING_TIMEOUT_MS);
    expect(preparingTimedOut.value).toBe(true);
    expect(refresh).toHaveBeenCalled(); // 换文案不停轮询

    // 超时后下一拍照常重拉（仍在 6 次封顶之内）
    const calls = refresh.mock.calls.length;
    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    expect(refresh.mock.calls.length).toBe(calls + 1);
    expect(preparingTimedOut.value).toBe(true);
    stop();
  });

  it("再次 sync（换基金对 / 重新加载）重置节奏与超时态", async () => {
    const refresh = vi.fn(async () => ["000002"]);
    const { preparingTimedOut, sync, stop } = useFundComparePending(refresh);

    sync(["000002"]);
    await vi.advanceTimersByTimeAsync(PREPARING_TIMEOUT_MS);
    expect(preparingTimedOut.value).toBe(true);
    const beforeResync = refresh.mock.calls.length;

    sync(["000002"]); // stop 旧节奏 + 重新计时
    expect(preparingTimedOut.value).toBe(false);

    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    expect(refresh.mock.calls.length).toBe(beforeResync + 1); // 新周期第一拍
    stop();
  });

  it("轮询失败（refresh 返回 null）：停轮询并复位，不抛错不残留定时器", async () => {
    const refresh = vi.fn(async () => null);
    const { pendingCodes, preparingTimedOut, sync, stop } =
      useFundComparePending(refresh);

    sync(["000002"]);
    expect(pendingCodes.value).toEqual(["000002"]);

    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(pendingCodes.value).toEqual([]);
    expect(preparingTimedOut.value).toBe(false);

    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS * 3);
    expect(refresh).toHaveBeenCalledTimes(1); // 已收工，不再重拉
    stop();
  });

  it("stop()（关闭抽屉 / 复位）：清定时器并清空待准备态，后续不再重拉", async () => {
    const refresh = vi.fn(async () => ["000002"]);
    const { pendingCodes, sync, stop } = useFundComparePending(refresh);

    sync(["000002"]);
    stop();
    expect(pendingCodes.value).toEqual([]);

    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS * 3);
    expect(refresh).not.toHaveBeenCalled();
  });
});
