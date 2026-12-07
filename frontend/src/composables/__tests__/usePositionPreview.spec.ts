/**
 * 「本次变更」预演的前端壳：防抖、丢弃过期响应、静默失败。
 *
 * 三条都是**看不见的错误**，全靠用例钉住：
 * 1. 逐键请求会把输入框变成请求风暴（金额是连续输入的）；
 * 2. 慢请求后到会把新结果覆盖成旧数字——用户看到的与输入框对不上，还以为是后端算错；
 * 3. 预览失败**不能**变成提交前的硬闸门（它是辅助信息，不是前置条件）。
 */
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import { nextTick, ref } from "vue";
import type { PositionCreate, PositionPreview } from "@/api/types";

const { previewMock } = vi.hoisted(() => ({ previewMock: vi.fn() }));

vi.mock("@/api/positions", () => ({ previewPosition: previewMock }));

import { usePositionPreview } from "../usePositionPreview";

function payload(price: number): PositionCreate {
  return {
    symbol: "SZ128039",
    market: "CN_A",
    type: "bond",
    quantity: 30,
    avg_price: price,
    trade_date: "2024-06-04",
    op_type: "sell",
    position_id: 500
  };
}

function previewOf(price: number): PositionPreview {
  return {
    valid: true,
    op_type: "sell",
    error: null,
    position: {
      id: 500,
      symbol: "SZ128039",
      name: "三力转债",
      asset_type: "bond",
      quantity_before: 30,
      quantity_after: 0,
      avg_price_before: 120,
      avg_price_after: 120,
      cleared: true,
      created: false
    },
    cash: {
      net: 3120,
      received: 3120,
      paid: 0,
      fee: 0,
      direction: "in"
    },
    realized_pnl: price,
    transactions: [],
    warnings: [{ code: "position_cleared", message: "此笔将清空该持仓" }]
  };
}

describe("usePositionPreview", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    previewMock.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("连续改价只发一次请求（防抖）", async () => {
    previewMock.mockResolvedValue({ data: previewOf(105) });
    const source = ref<PositionCreate | null>(payload(100));
    usePositionPreview(source, { delay: 300 });

    source.value = payload(101);
    await nextTick();
    source.value = payload(102);
    await nextTick();
    source.value = payload(103);
    await nextTick();

    expect(previewMock).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(300);
    expect(previewMock).toHaveBeenCalledTimes(1);
    expect(previewMock.mock.calls[0][0].avg_price).toBe(103);
  });

  it("旧请求晚到不得覆盖新结果", async () => {
    let resolveSlow: (v: unknown) => void = () => {};
    previewMock.mockImplementationOnce(
      () => new Promise(resolve => (resolveSlow = resolve))
    );
    const source = ref<PositionCreate | null>(payload(100));
    const { preview } = usePositionPreview(source, { delay: 300 });

    await vi.advanceTimersByTimeAsync(300); // 慢请求发出
    expect(previewMock).toHaveBeenCalledTimes(1);

    // 载荷再变 → 第二个请求（后发先至）
    previewMock.mockResolvedValueOnce({ data: previewOf(105.902) });
    source.value = payload(105.902);
    await nextTick();
    await vi.advanceTimersByTimeAsync(300);
    await nextTick();
    expect(preview.value?.position?.quantity_after).toBe(0);

    // 慢请求此刻才回来：必须被丢弃，不能把 105.902 的结果顶掉
    resolveSlow({ data: previewOf(-480) });
    await nextTick();
    expect(previewMock).toHaveBeenCalledTimes(2);
    expect(preview.value?.realized_pnl).toBe(105.902);
  });

  it("接口报错时静默清空，不抛给界面", async () => {
    previewMock.mockRejectedValue(new Error("network"));
    const source = ref<PositionCreate | null>(payload(104));
    const { preview, loading } = usePositionPreview(source, { delay: 100 });

    await vi.advanceTimersByTimeAsync(100);
    await nextTick();

    expect(preview.value).toBeNull();
    expect(loading.value).toBe(false);
  });

  it("载荷不完整时不发请求，并清掉旧结论", async () => {
    previewMock.mockResolvedValue({ data: previewOf(105) });
    const source = ref<PositionCreate | null>(payload(105));
    const { preview } = usePositionPreview(source, { delay: 100 });

    await vi.advanceTimersByTimeAsync(100);
    await nextTick();
    expect(preview.value).not.toBeNull();

    source.value = null;
    await nextTick();
    await vi.advanceTimersByTimeAsync(100);
    expect(previewMock).toHaveBeenCalledTimes(1);
    expect(preview.value).toBeNull();
  });
});
