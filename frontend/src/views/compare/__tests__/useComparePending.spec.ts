import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * 对比页「准备中」局部轮询（#4305）行为判据。
 *
 * 与详情页 #4313 的 `useSectionPending.spec.ts` 同范式：本仓 vitest 跑在 node 环境
 * （无 @vue/test-utils），组件挂载交给 e2e；这里直接调 composable，并把
 * onBeforeUnmount 换成可断言的 spy——「卸载即停」的接线判据由该 spy 的注册参数验证，
 * 行为判据（节流 / 封顶 / 收敛 / 超时降级 / 换标的重新计时）用假计时器跑。
 */
const onBeforeUnmountSpy = vi.fn();

vi.mock("vue", async importOriginal => {
  const actual = await importOriginal<typeof import("vue")>();
  return { ...actual, onBeforeUnmount: onBeforeUnmountSpy };
});

const { PENDING_POLL_INTERVAL_MS, PENDING_POLL_MAX, PREPARING_TIMEOUT_MS } =
  await import("../compareModel");
const { useComparePending } = await import("../composables/useComparePending");
type CompareResult = import("@/api/products/compare").CompareResult;

/** 最小对比信封：只带 pending 判据需要的字段 */
function pendingResult(keys: string[]): CompareResult {
  return {
    kind: "fund",
    limits: { min: 2, max: 5 },
    basis: "absolute",
    columns: [
      { key: "A", name: "基金A" },
      { key: "B", name: "基金B" }
    ],
    trend: { range: "1Y", available: false, reason: null, series: [] },
    blocks: [],
    caveats: [],
    pending_keys: keys
  };
}

describe("useComparePending：对比页「准备中」局部轮询（#4305）", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    onBeforeUnmountSpy.mockClear();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("注册 onBeforeUnmount 清理：卸载即停、清 pending 并复位超时态", async () => {
    const refresh = vi.fn(async () => pendingResult(["B"]));
    const inst = useComparePending(refresh);
    expect(onBeforeUnmountSpy).toHaveBeenCalledTimes(1);
    expect(typeof onBeforeUnmountSpy.mock.calls[0][0]).toBe("function");

    inst.sync(pendingResult(["B"]));
    expect(inst.pendingKeys.value).toEqual(["B"]);

    const unmountHook = onBeforeUnmountSpy.mock.calls[0][0] as () => void;
    unmountHook();
    expect(inst.pendingKeys.value).toEqual([]);
    expect(inst.preparingTimedOut.value).toBe(false);

    // 卸载后定时器已清：不再重拉（不泄漏轮询）
    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS * 3);
    expect(refresh).not.toHaveBeenCalled();
    inst.stop();
  });

  it("旧后端兼容：sync(null) / 无 pending_keys / 空数组 → 零请求空转", async () => {
    const refresh = vi.fn(async () => null);
    const { pendingKeys, sync, stop } = useComparePending(refresh);

    sync(null);
    sync({ ...pendingResult([]), pending_keys: undefined });
    sync(pendingResult([]));
    await vi.advanceTimersByTimeAsync(
      PENDING_POLL_INTERVAL_MS * (PENDING_POLL_MAX + 2)
    );

    expect(refresh).not.toHaveBeenCalled();
    expect(pendingKeys.value).toEqual([]);
    stop();
  });

  it("sync(pending_keys)：占位后按 4s 静默重拉，pending 随响应刷新、清空即停", async () => {
    let response: CompareResult | null = pendingResult(["B"]);
    const refresh = vi.fn(async () => response);
    const { pendingKeys, preparingTimedOut, sync, stop } =
      useComparePending(refresh);

    sync(response);
    expect(pendingKeys.value).toEqual(["B"]);
    expect(refresh).not.toHaveBeenCalled(); // 首个响应已到手，不立刻重拉

    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(pendingKeys.value).toEqual(["B"]);

    // 第二轮响应换了待准备列 → pendingKeys 跟着响应走
    response = pendingResult(["A"]);
    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    expect(refresh).toHaveBeenCalledTimes(2);
    expect(pendingKeys.value).toEqual(["A"]);

    // 第三轮回填完成（pending_keys 清空）→ stop，超时态一并复位
    response = pendingResult([]);
    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    expect(refresh).toHaveBeenCalledTimes(3);
    expect(pendingKeys.value).toEqual([]);
    expect(preparingTimedOut.value).toBe(false);

    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS * 3);
    expect(refresh).toHaveBeenCalledTimes(3); // 已停，不打死亡循环
    stop();
  });

  it("封顶：拉满 PENDING_POLL_MAX 次仍缺 → 停轮询并复位（回落诚实空态）", async () => {
    const refresh = vi.fn(async () => pendingResult(["B"]));
    const { pendingKeys, preparingTimedOut, sync, stop } =
      useComparePending(refresh);

    sync(pendingResult(["B"]));
    for (let i = 0; i < PENDING_POLL_MAX; i++) {
      await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    }
    expect(refresh).toHaveBeenCalledTimes(PENDING_POLL_MAX);

    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS * 3);
    expect(refresh).toHaveBeenCalledTimes(PENDING_POLL_MAX);
    expect(pendingKeys.value).toEqual([]);
    expect(preparingTimedOut.value).toBe(false);
    stop();
  });

  it("超时降级：8s 后 preparingTimedOut 置位，轮询继续不中断", async () => {
    const refresh = vi.fn(async () => pendingResult(["B"]));
    const { preparingTimedOut, sync, stop } = useComparePending(refresh);

    sync(pendingResult(["B"]));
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

  it("再次 sync（换标的 / 重新加载）重置节奏与超时态", async () => {
    const refresh = vi.fn(async () => pendingResult(["B"]));
    const { preparingTimedOut, sync, stop } = useComparePending(refresh);

    sync(pendingResult(["B"]));
    await vi.advanceTimersByTimeAsync(PREPARING_TIMEOUT_MS);
    expect(preparingTimedOut.value).toBe(true);
    const beforeResync = refresh.mock.calls.length;

    sync(pendingResult(["B"])); // stop 旧节奏 + 重新计时
    expect(preparingTimedOut.value).toBe(false);

    await vi.advanceTimersByTimeAsync(PENDING_POLL_INTERVAL_MS);
    expect(refresh.mock.calls.length).toBe(beforeResync + 1); // 新周期第一拍
    stop();
  });
});
