/**
 * 「这一笔流水属于哪一轮」——流水页「所属轮次」入口的定位契约。
 *
 * ## 守的是什么
 *
 * 入口本身很轻，判错却会静默说谎：
 *
 * 1. **按 `txn_id` 认轮**：改成「日期落在首买~末卖之间」会同时命中相邻两轮
 *    （A 轮末卖与 B 轮首买常在同一周），抽屉里就可能是**别人的**盈亏；
 * 2. **找不到不打开抽屉**：打开一个没有轮次的抽屉等于给用户一片「--」，
 *    比一句「未归入任何轮次」更像 bug；
 * 3. **同一 symbol 只取一次**：一页流水里同一只标的常有建仓/加仓/减仓好几笔，
 *    每点一次重拉一次纯属浪费（且逐笔响应大一个量级）；
 * 4. **失败不写缓存**：把 rejected 的 Promise 缓存下来，用户重试永远失败。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

// `vi.mock` 会被提升到文件顶部，工厂里只能引用 `vi.hoisted` 出来的东西
const { info, error } = vi.hoisted(() => ({
  info: vi.fn(),
  error: vi.fn()
}));

vi.mock("element-plus", () => ({ ElMessage: { info, error } }));
vi.mock("@/api/summary", () => ({ getClearedCycles: vi.fn() }));

import { getClearedCycles } from "@/api/summary";
import { useTxnCycle } from "../useTxnCycle";

const mockedGet = vi.mocked(getClearedCycles);

/**
 * 一轮带逐笔的周期（字段按 `ClearedCycle` 最小可用集）。
 *
 * 这里**不能**写成 `as never`：`never` 上不能做对象展开（`{ ...cycle(3), is_open: true }`
 * 会被 tsc 判 TS2698），而「进行中轮次」那条用例正好要展开。类型宽松交给
 * `mockResolvedValue(... as never)` 那一层。
 */
const cycle = (number: number, txnIds: number[]) => ({
  symbol: "600519",
  identity: "SH600519",
  name: "贵州茅台",
  cycle_number: number,
  legs: txnIds.map(id => ({ txn_id: id, txn_type: "sell" }))
});

const payload = (cycles: unknown[], open: unknown[] = []) => ({
  data: { cycles, open_cycles: open, summary: {} }
});

beforeEach(() => {
  vi.clearAllMocks();
});

describe("useTxnCycle", () => {
  it("按 txn_id 命中所属轮次并打开抽屉", async () => {
    mockedGet.mockResolvedValue(
      payload([cycle(1, [11, 12]), cycle(2, [21])]) as never
    );
    const { drawerVisible, selected, openByTxn } = useTxnCycle();

    await openByTxn({ id: 21, symbol: "600519" });

    expect(drawerVisible.value).toBe(true);
    expect(selected.value?.cycle_number).toBe(2);
  });

  it("进行中的轮次同样能命中（open_cycles 一起参与匹配）", async () => {
    mockedGet.mockResolvedValue(
      payload([], [{ ...cycle(3, [31]), is_open: true }]) as never
    );
    const { drawerVisible, selected, openByTxn } = useTxnCycle();

    await openByTxn({ id: 31, symbol: "600519" });

    expect(drawerVisible.value).toBe(true);
    expect(selected.value?.is_open).toBe(true);
  });

  it("没有对应轮次：不打开抽屉，只给一句解释", async () => {
    mockedGet.mockResolvedValue(payload([cycle(1, [11])]) as never);
    const { drawerVisible, selected, openByTxn } = useTxnCycle();

    await openByTxn({ id: 999, symbol: "600519" });

    expect(drawerVisible.value).toBe(false);
    expect(selected.value).toBeNull();
    expect(info).toHaveBeenCalledTimes(1);
  });

  it("同一 symbol 只取一次（多笔流水共用一份轮次）", async () => {
    mockedGet.mockResolvedValue(
      payload([cycle(1, [11]), cycle(2, [21])]) as never
    );
    const { openByTxn } = useTxnCycle();

    await openByTxn({ id: 11, symbol: "600519" });
    await openByTxn({ id: 21, symbol: "600519" });

    expect(mockedGet).toHaveBeenCalledTimes(1);
  });

  it("定位这一趟要带 include_cash_equivalents（货基卖出也有轮次）", async () => {
    mockedGet.mockResolvedValue(payload([]) as never);
    const { openByTxn } = useTxnCycle();

    await openByTxn({ id: 1, symbol: "000198" });

    expect(mockedGet).toHaveBeenCalledWith(
      expect.objectContaining({
        symbol: "000198",
        include_legs: true,
        include_open: true,
        include_cash_equivalents: true
      })
    );
  });

  it("无代码的流水：不发请求，直接说清原因", async () => {
    const { drawerVisible, openByTxn } = useTxnCycle();

    await openByTxn({ id: 5, symbol: null });

    expect(mockedGet).not.toHaveBeenCalled();
    expect(drawerVisible.value).toBe(false);
    expect(info).toHaveBeenCalledTimes(1);
  });

  it("取数失败：报错且不缓存失败结果（重试还能再请求）", async () => {
    mockedGet.mockRejectedValueOnce(new Error("boom"));
    mockedGet.mockResolvedValueOnce(payload([cycle(1, [11])]) as never);
    const { drawerVisible, selected, openByTxn } = useTxnCycle();

    await openByTxn({ id: 11, symbol: "600519" });
    expect(error).toHaveBeenCalledTimes(1);
    expect(drawerVisible.value).toBe(false);

    await openByTxn({ id: 11, symbol: "600519" });
    expect(mockedGet).toHaveBeenCalledTimes(2);
    expect(drawerVisible.value).toBe(true);
    expect(selected.value?.cycle_number).toBe(1);
  });
});
