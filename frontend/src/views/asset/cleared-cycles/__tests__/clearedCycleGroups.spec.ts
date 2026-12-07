// src/views/asset/cleared-cycles/__tests__/clearedCycleGroups.spec.ts
/**
 * 清仓轮次按月分组纯函数单测。
 *
 * 覆盖纪律：
 * - 合计为 `null`（全部不可算）与 `0`（真不赚不亏）必须区分；
 * - 缺 `last_sell_date` 的周期单独成组排最后，**不塞进任何一个月**（归错月比不归月更糟）；
 * - 组内按末卖日降序（字符串比较，不做 Date 转换，避免时区把日期挪一天）。
 */
import { describe, expect, it } from "vitest";
import {
  UNKNOWN_MONTH_KEY,
  groupCyclesByMonth,
  monthLabel
} from "../clearedCycleGroups";
import type { ClearedCycle } from "@/api/summary";

const cycle = (over: Partial<ClearedCycle> = {}): ClearedCycle => ({
  symbol: "000001",
  name: "测试标的",
  cycle_number: 1,
  first_buy_date: "2026-01-01",
  last_sell_date: "2026-11-09",
  buy_count: 1,
  sell_count: 1,
  trade_count: 2,
  total_buy_amount: 1000,
  total_sell_amount: 1050,
  realized_pnl: 50,
  pnl_pct: 5,
  avg_holding_days: 30,
  ledger_names: [],
  dividend_total: null,
  pnl_known: true,
  caveats: [],
  ...over
});

describe("groupCyclesByMonth", () => {
  it("按月分组，月份降序、组内按末卖日降序", () => {
    const groups = groupCyclesByMonth([
      cycle({ last_sell_date: "2026-09-10", realized_pnl: 1 }),
      cycle({ last_sell_date: "2026-11-09", realized_pnl: 2 }),
      cycle({ last_sell_date: "2026-09-28", realized_pnl: 3 })
    ]);
    expect(groups.map(g => g.key)).toEqual(["2026-11", "2026-09"]);
    expect(groups[1].cycles.map(c => c.last_sell_date)).toEqual([
      "2026-09-28",
      "2026-09-10"
    ]);
  });

  it("当月合计只加可算的，并记录不可算条数", () => {
    const groups = groupCyclesByMonth([
      cycle({ last_sell_date: "2026-09-10", realized_pnl: 594.7 }),
      cycle({ last_sell_date: "2026-09-11", realized_pnl: 100.3 }),
      cycle({
        last_sell_date: "2026-09-12",
        realized_pnl: null,
        pnl_known: false
      })
    ]);
    expect(groups[0].totalPnl).toBe(695);
    expect(groups[0].unknownCount).toBe(1);
  });

  it("整月都不可算时合计为 null（不是 0）", () => {
    const groups = groupCyclesByMonth([
      cycle({
        last_sell_date: "2026-09-10",
        realized_pnl: null,
        pnl_known: false
      })
    ]);
    expect(groups[0].totalPnl).toBeNull();
    expect(groups[0].unknownCount).toBe(1);
  });

  it("浮点累加不留尾数（594.7 + 100.3 = 695 而不是 695.0000000001）", () => {
    const groups = groupCyclesByMonth([
      cycle({ last_sell_date: "2026-09-01", realized_pnl: 0.1 }),
      cycle({ last_sell_date: "2026-09-02", realized_pnl: 0.2 })
    ]);
    expect(groups[0].totalPnl).toBe(0.3);
  });

  it("缺末卖日的周期单独成组，固定排最后", () => {
    const groups = groupCyclesByMonth([
      cycle({ last_sell_date: null, realized_pnl: 10 }),
      cycle({ last_sell_date: "2026-09-10", realized_pnl: 20 })
    ]);
    expect(groups.map(g => g.key)).toEqual(["2026-09", UNKNOWN_MONTH_KEY]);
    expect(groups[1].label).toBe("日期缺失");
  });

  it("空输入返回空数组", () => {
    expect(groupCyclesByMonth([])).toEqual([]);
  });
});

describe("monthLabel", () => {
  it("把 YYYY-MM 转成中文年月，月份去前导零", () => {
    expect(monthLabel("2026-09")).toBe("2026 年 9 月");
    expect(monthLabel("2026-11")).toBe("2026 年 11 月");
  });

  it("非法输入原样返回，不抛错", () => {
    expect(monthLabel("abc")).toBe("abc");
  });
});
