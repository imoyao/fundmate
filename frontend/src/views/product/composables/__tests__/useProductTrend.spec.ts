// 走势卡：默认区间跟「建仓」+ 买卖点落不下时必须说话（#2857）。
//
// ## WHY 有这份文件
//
// 这条链路的失效方式在本轮真机里完整演过一遍：默认 3M 把 3 个月以前的交易整批裁掉
// → `markerData` 一个点都产不出 → `hasMarkers` 为 false → **连「买卖点」勾选框都
// 一起消失**。用户在折线视图里找来找去，看到的是一个「没有这个功能」的界面，
// 而代码侧没有任何报错。这类缺陷只有把「区间是怎么定的」「落不下时说了什么」
// 这两条断言钉住，才不会下次再被当成「用户没找到」。
import { describe, it, expect, vi } from "vitest";
import { ref } from "vue";

const mocks = vi.hoisted(() => ({
  getProductTrend: vi.fn(),
  getTradeTimeline: vi.fn()
}));

vi.mock("@/api/products", () => ({
  getProductTrend: mocks.getProductTrend,
  getTradeTimeline: mocks.getTradeTimeline
}));

import { useProductTrend } from "../useProductTrend";

/** 让 watch 的异步回调与两次请求都跑完（node 环境下没有 flushPromises 依赖） */
const flush = async () => {
  for (let i = 0; i < 4; i++) await new Promise(r => setTimeout(r, 0));
};

function trendPayload(dates: string[]) {
  return {
    data: {
      symbol: "SZ002726",
      kind: "close",
      dates,
      values: dates.map((_, i) => 10 + i * 0.1),
      source: "测试源",
      basis: "前复权收盘价",
      range: "3M",
      requested_days: 90,
      available_days: 90,
      ohlc: dates.map((d, i) => ({
        date: d,
        open: 10 + i * 0.1,
        close: 10 + i * 0.1,
        high: 10.2 + i * 0.1,
        low: 9.8 + i * 0.1,
        volume: 1000
      }))
    }
  };
}

function timelinePayload(tradeDates: string[]) {
  const points = tradeDates.map((date, i) => ({
    txn_id: i + 1,
    date,
    side: "buy" as const,
    amount_yuan: 1550,
    quantity: 1000,
    price_yuan: 15.5,
    fee_yuan: 5,
    confirm_date: date,
    account_name: "测试账户",
    cost_before_avg_yuan: null,
    cost_after_yuan: 1550,
    closed: false
  }));
  return {
    data: {
      symbol: "SZ002726",
      points,
      cost_line: tradeDates.map(d => ({
        date: d,
        avg_cost_yuan: 15.5,
        cost_yuan: 1550
      })),
      contributions: [],
      profit_line: tradeDates.map((d, i) => ({
        date: d,
        realized_yuan: 0,
        invested_yuan: 1550 * (i + 1)
      })),
      summary: {
        buy_count: points.length,
        sell_count: 0,
        dividend_count: 0,
        total_buy_amount_yuan: 1550 * points.length,
        total_sell_amount_yuan: 0,
        total_dividend_yuan: 0,
        total_fee_yuan: 5 * points.length,
        total_invested_yuan: 1550 * points.length,
        realized_pnl_yuan: 0,
        first_trade_date: tradeDates[0] ?? null,
        last_trade_date: tradeDates.at(-1) ?? null,
        current_quantity: 1000 * points.length,
        current_cost_yuan: 1550 * points.length,
        current_avg_cost_yuan: 15.5,
        ignored_count: 0,
        ignored_types: {}
      }
    }
  };
}

async function boot(trendDates: string[], tradeDates: string[]) {
  mocks.getProductTrend.mockResolvedValue(trendPayload(trendDates));
  mocks.getTradeTimeline.mockResolvedValue(timelinePayload(tradeDates));
  const state = useProductTrend({
    symbol: ref("SZ002726"),
    hasPosition: ref(true),
    assetType: ref("stock")
  });
  await flush();
  return state;
}

/** 最近一次走势请求带的参数（区间自动切换后看它） */
function lastTrendArgs() {
  return mocks.getProductTrend.mock.calls.at(-1)?.[0];
}

describe("默认区间跟建仓（#2857）", () => {
  it("首笔买入日在 3M 之外 → 区间自动切到「建仓」，并用首笔日作 start", async () => {
    const state = await boot(
      ["2026-09-01", "2026-09-02", "2026-09-03"],
      ["2026-07-07", "2026-07-13"]
    );

    expect(state.range.value).toBe("HOLDING");
    expect(lastTrendArgs()).toMatchObject({ start: "2026-07-07" });
  });

  it("用户手动选过区间后不再自动改（只帮他选一次，不替他每次决定）", async () => {
    const state = await boot(["2026-09-01", "2026-09-02"], ["2026-07-07"]);
    state.pickRange("3M");
    await flush();

    expect(state.range.value).toBe("3M");
    expect(lastTrendArgs()).not.toHaveProperty("start");
  });

  it("没有流水（未持有）时保持 3M —— 没有建仓期可言", async () => {
    mocks.getProductTrend.mockResolvedValue(
      trendPayload(["2026-09-01", "2026-09-02"])
    );
    mocks.getTradeTimeline.mockResolvedValue(timelinePayload([]));
    const state = useProductTrend({
      symbol: ref("SZ002726"),
      hasPosition: ref(false),
      assetType: ref("stock")
    });
    await flush();

    expect(state.range.value).toBe("3M");
    expect(mocks.getTradeTimeline).not.toHaveBeenCalled();
  });
});

describe("买卖点落不下时必须说话（#2857）", () => {
  it("交易全在走势起点之前 → 报「行情自哪天起」，不报「本区间无买卖」", async () => {
    const state = await boot(
      ["2026-09-01", "2026-09-02"],
      ["2026-07-07", "2026-07-13"]
    );
    state.candleView.value = "line";
    await flush();

    // 数据被完全裁掉：这正是真机上「勾选框消失」的那个状态
    expect(state.hasMarkers.value).toBe(false);
    expect(state.markersHint.value).toContain("2026-09-01");
    expect(state.markersHint.value).toContain("2 笔");
  });

  it("交易落在轴上 → 正常出点，提示为空", async () => {
    const state = await boot(
      ["2026-07-07", "2026-07-10", "2026-07-13"],
      ["2026-07-07"]
    );
    state.candleView.value = "line";
    await flush();

    expect(state.sizedMarkers.value.buy.length).toBe(1);
    expect(state.markersHint.value).toBe("");
  });

  it("K 线视图下不说话（另有「折线视图才叠加」那句，不能两句互相打架）", async () => {
    const state = await boot(["2026-09-01", "2026-09-02"], ["2026-07-07"]);
    // 默认就是 K 线视图

    expect(state.markersHint.value).toBe("");
  });

  it("提示语一键切到折线：买卖点从被挡住变成可见", async () => {
    const state = await boot(
      ["2026-07-07", "2026-07-10", "2026-07-13"],
      ["2026-07-10"]
    );
    expect(state.candleView.value).toBe("candle");
    expect(state.tradesHiddenByView.value).toBe(true);

    state.switchToLineView();
    await flush();

    expect(state.candleView.value).toBe("line");
    expect(state.tradesHiddenByView.value).toBe(false);
    expect(state.sizedMarkers.value.buy.length).toBe(1);
  });
});

describe("叠加层与主曲线同量纲（#3625）", () => {
  /** 分红型场外基金：净值 2.45，单位成本 0.82（160222 真机量级） */
  async function bootDividendFund() {
    const dates = ["2026-09-01", "2026-09-02", "2026-09-03"];
    const base = trendPayload(dates);
    mocks.getProductTrend.mockResolvedValue({
      data: { ...base.data, values: dates.map(() => 2.45) }
    });
    const tl = timelinePayload(dates);
    mocks.getTradeTimeline.mockResolvedValue({
      data: {
        ...tl.data,
        points: dates.map((d, i) => ({
          txn_id: i + 1,
          date: d,
          side: "buy" as const,
          amount_yuan: 82,
          quantity: 100,
          price_yuan: 0.82,
          fee_yuan: 0,
          confirm_date: d,
          account_name: "测试账户",
          // 单位口径：0.82 < 0.9 → 旧判据会判「低于成本」
          cost_before_avg_yuan: 0.9,
          // 累计口径：2.46 > 2.45 → 图上实际在成本线上方
          cost_before_acc_yuan: 2.45,
          price_acc_yuan: 2.46,
          cost_after_yuan: 82,
          closed: false
        })),
        cost_line: dates.map(d => ({
          date: d,
          avg_cost_yuan: 0.82,
          avg_cost_acc_yuan: 2.45,
          cost_yuan: 82
        }))
      }
    });
    const state = useProductTrend({
      symbol: ref("160222"),
      hasPosition: ref(true),
      assetType: ref("fund")
    });
    await flush();
    return state;
  }

  it("成本线取累计净值口径：与净值同量级（旧实现 0.82 / 2.45 = 0.33）", async () => {
    const state = await bootDividendFund();
    const cost = state.costSeriesData.value.filter(
      (v): v is number => v !== null
    );
    const values = state.trend.value?.values ?? [];

    expect(cost.length).toBe(3);
    const ratio = Math.max(...cost) / Math.max(...values);
    expect(ratio).toBeGreaterThan(0.8);
    expect(ratio).toBeLessThan(1.2);
    // 真实单位成本另路可取（tooltip 双显不能把「我花多少钱买的」藏掉）
    expect(state.costUnitSeriesData.value[0]).toBe(0.82);
  });

  it("空心判定走累计口径：图上的相对位置与编码一致", async () => {
    const state = await bootDividendFund();
    const buy = state.sizedMarkers.value.buy;

    expect(buy.length).toBe(3);
    // 单位口径会判 below=true（0.82 < 0.9），但图上点在成本线上方 —— 编码要跟图走
    expect(buy[0].below).toBe(false);
    expect(buy[0].avgAccPrice).toBeCloseTo(2.46, 6);
    // 偏离度仍按单位口径给数：那是「我花的钱 vs 当时成本」，用户能手算复核
    expect(buy[0].deviation).toBeCloseTo(-8.89, 2);
  });
});
