/**
 * 统一提交层的卖出重复确认回归网。
 *
 * 防呆落在唯一写入口（usePositionSubmit），不是各个表单自己写一份——否则买入 /
 * 卖出 / OCR 各长一套，必然漂移。这里钉住四件事：取消不写、确认才写、查库失败
 * 照常写（软提示不能变成硬闸门）、非卖出不查库。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { PositionCreate } from "@/api/types";

const { getTransactionsMock, createPositionMock, confirmMock, emitterMock } =
  vi.hoisted(() => ({
    getTransactionsMock: vi.fn(),
    createPositionMock: vi.fn(),
    confirmMock: vi.fn(),
    emitterMock: { emit: vi.fn() }
  }));

vi.mock("@/api/transactions", () => ({ getTransactions: getTransactionsMock }));
vi.mock("@/api/positions", () => ({ createPosition: createPositionMock }));
vi.mock("@/utils/mitt", () => ({ emitter: emitterMock }));
vi.mock("@/utils/idempotency", () => ({
  genIdempotencyKey: () => "idem-test"
}));
vi.mock("element-plus", () => ({
  ElMessage: { success: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: confirmMock }
}));

import { usePositionSubmit } from "../usePositionSubmit";

function sellBody(over: Partial<PositionCreate> = {}): PositionCreate {
  return {
    symbol: "162411",
    type: "fund",
    op_type: "sell",
    ledger_id: 7,
    venue: "OTC",
    quantity: 132,
    avg_price: 1.13,
    trade_date: "2026-01-30",
    ...over
  } as PositionCreate;
}

function existingRow() {
  return {
    id: 4511,
    ledger_id: 7,
    position_id: null,
    position_name: "华宝油气",
    symbol: "SZ162411",
    type: "sell",
    asset_type: "etf",
    trade_date: "2026-01-30",
    confirm_date: null,
    quantity: 132,
    price: 0.828
  };
}

describe("卖出重复确认", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getTransactionsMock.mockResolvedValue({ data: [existingRow()] });
    createPositionMock.mockResolvedValue({ data: {} });
  });

  it("命中后用户取消：不写库（旧代码必败）", async () => {
    confirmMock.mockRejectedValue(new Error("cancel"));
    const { submitPosition } = usePositionSubmit();
    expect(await submitPosition(sellBody())).toBe(false);
    expect(createPositionMock).not.toHaveBeenCalled();
  });

  it("命中后用户确认：才写库（旧代码必败）", async () => {
    confirmMock.mockResolvedValue(undefined);
    const { submitPosition } = usePositionSubmit();
    expect(await submitPosition(sellBody())).toBe(true);
    expect(createPositionMock).toHaveBeenCalledTimes(1);
    expect(confirmMock).toHaveBeenCalledTimes(1);
  });

  it("查库失败：照常写库，防呆不升级成硬闸门（旧代码无此分支）", async () => {
    getTransactionsMock.mockRejectedValue(new Error("network"));
    const { submitPosition } = usePositionSubmit();
    expect(await submitPosition(sellBody())).toBe(true);
    expect(confirmMock).not.toHaveBeenCalled();
    expect(createPositionMock).toHaveBeenCalledTimes(1);
  });

  it("没有重复流水：不弹确认，直接写库", async () => {
    getTransactionsMock.mockResolvedValue({ data: [] });
    const { submitPosition } = usePositionSubmit();
    expect(await submitPosition(sellBody())).toBe(true);
    expect(confirmMock).not.toHaveBeenCalled();
    expect(createPositionMock).toHaveBeenCalledTimes(1);
  });

  it("买入：不查库也不弹确认（机制只加在卖出）", async () => {
    const { submitPosition } = usePositionSubmit();
    expect(await submitPosition(sellBody({ op_type: "buy" }))).toBe(true);
    expect(getTransactionsMock).not.toHaveBeenCalled();
    expect(confirmMock).not.toHaveBeenCalled();
    expect(createPositionMock).toHaveBeenCalledTimes(1);
  });
});
