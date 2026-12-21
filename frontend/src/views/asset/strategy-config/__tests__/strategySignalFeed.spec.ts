import { describe, expect, it } from "vitest";
import type {
  DiagnosisItem,
  EngineSignal,
  EngineStrategyMeta,
  SignalAction
} from "@/api/strategyEngine";
import { toSignalFeedItems } from "../components/strategySignalFeed";

/**
 * 策略信号条目模型（`docs/design/strategy-diagnosis-in-notifications.md` §3）。
 *
 * 判据全在纯函数上：过滤 / 排序 / 去重 / 截断 / 跳转路径 / 回退，
 * 组件只渲染结果，不重算任何一条。
 */

const STRATEGIES: EngineStrategyMeta[] = [
  {
    code: "trend_following",
    name: "趋势跟踪",
    family: "timing",
    summary: "",
    discipline: "",
    params: {},
    required_data: ["nav"]
  }
];

function signal(
  overrides: Partial<EngineSignal> & { action?: SignalAction } = {}
): EngineSignal {
  return {
    strategy_code: "trend_following",
    symbol: "004369",
    action: "sell",
    state: "active",
    reason: "净值跌破慢线",
    metrics: {},
    as_of: "2026-12-17",
    state_since: "2026-12-10",
    ...overrides
  } as EngineSignal;
}

function item(overrides: Partial<DiagnosisItem> = {}): DiagnosisItem {
  return {
    symbol: "004369",
    name: "交银优择 C",
    asset_type: "fund",
    sample_size: 260,
    as_of: "2026-12-17",
    data_sufficient: true,
    signals: [signal()],
    ...overrides
  };
}

describe("toSignalFeedItems", () => {
  it("过滤 watch 与 data_sufficient=false 的信号", () => {
    const items = [
      item({
        signals: [signal({ action: "watch" }), signal({ action: "reduce" })]
      }),
      item({
        symbol: "000001",
        data_sufficient: false,
        signals: [signal({ action: "sell" })]
      })
    ];
    const feed = toSignalFeedItems(items, STRATEGIES, 5);
    expect(feed.items).toHaveLength(1);
    expect(feed.items[0].action).toBe("reduce");
    expect(feed.total).toBe(1);
  });

  it("按 sell → reduce → hold → buy 排序；同档按日期倒序", () => {
    const items = [
      item({
        symbol: "A",
        name: "A",
        signals: [signal({ action: "buy", symbol: "A" })]
      }),
      item({
        symbol: "B",
        name: "B",
        signals: [signal({ action: "hold", symbol: "B" })]
      }),
      item({
        symbol: "C",
        name: "C",
        signals: [signal({ action: "sell", symbol: "C", as_of: "2026-12-01" })]
      }),
      item({
        symbol: "D",
        name: "D",
        signals: [
          signal({
            action: "reduce",
            symbol: "D",
            as_of: "2026-12-16"
          })
        ]
      }),
      item({
        symbol: "E",
        name: "E",
        signals: [
          signal({
            action: "reduce",
            symbol: "E",
            as_of: "2026-12-17"
          })
        ]
      })
    ];
    const feed = toSignalFeedItems(items, STRATEGIES, 10);
    expect(feed.items.map(f => f.symbol)).toEqual(["C", "E", "D", "B", "A"]);
  });

  it("同 symbol + strategy_code 只留一条", () => {
    const items = [
      item({
        signals: [
          signal({ action: "sell", as_of: "2026-12-10" }),
          signal({ action: "reduce", as_of: "2026-12-17" })
        ]
      })
    ];
    const feed = toSignalFeedItems(items, STRATEGIES, 5);
    expect(feed.items).toHaveLength(1);
    expect(feed.items[0].action).toBe("sell");
  });

  it("limit 截断、total 为截断前总数", () => {
    const items = ["A", "B", "C"].map(symbol =>
      item({ symbol, name: symbol, signals: [signal({ symbol })] })
    );
    const feed = toSignalFeedItems(items, STRATEGIES, 2);
    expect(feed.items).toHaveLength(2);
    expect(feed.total).toBe(3);
  });

  it("fund 走产品详情深链：/fund/004369?section=signal&strategy=", () => {
    const feed = toSignalFeedItems([item()], STRATEGIES, 5);
    expect(feed.items[0].path).toBe(
      "/fund/004369?section=signal&strategy=trend_following"
    );
  });

  it("不在详情白名单的品类（crypto）回退策略配置页", () => {
    // bond 自 #1864 起进了详情白名单，改用 crypto 当「不在白名单」的样本
    const crypto = item({ symbol: "BTC", asset_type: "crypto" });
    const feed = toSignalFeedItems([crypto], STRATEGIES, 5);
    expect(feed.items[0].path).toBe(
      "/asset/strategies?symbol=BTC&strategy=trend_following"
    );
  });

  it("name 为空回退 symbol；策略名未收录回退 code", () => {
    const feed = toSignalFeedItems(
      [item({ name: "", signals: [signal({ strategy_code: "unknown_x" })] })],
      STRATEGIES,
      5
    );
    expect(feed.items[0].name).toBe("004369");
    expect(feed.items[0].strategyName).toBe("unknown_x");
  });

  it("契约词与显示词分离；reason 做术语人话化；state_since 生成起始句", () => {
    const feed = toSignalFeedItems([item()], STRATEGIES, 5);
    const row = feed.items[0];
    expect(row.actionLabel).toBe("离场区间");
    expect(row.actionDisplay).toBe("跌破长期线");
    expect(row.reason).toBe("单位净值跌破60 日线");
    expect(row.sinceText).toBe("该状态自 2026-12-10 起");
    expect(row.timeText).toBe("12-17");
  });

  it("action_display 不出现买卖建议措辞", () => {
    const items = (["buy", "hold", "reduce", "sell"] as SignalAction[]).map(
      (action, i) => item({ symbol: `S${i}`, signals: [signal({ action })] })
    );
    const feed = toSignalFeedItems(items, STRATEGIES, 10);
    for (const row of feed.items) {
      expect(row).not.toHaveProperty("advice");
      expect(`${row.actionDisplay}${row.actionLabel}`).not.toMatch(
        /建议买入|建议卖出/
      );
    }
  });

  it("按 signal.strategy_code 取策略专属显示名与解释", () => {
    const valueRows = [
      item({
        signals: [
          signal({
            strategy_code: "value_investing",
            action: "reduce",
            reason: "指数PE 12.34、估值分位 75.0%，不低于 70% 高估线"
          })
        ]
      })
    ];
    const row = toSignalFeedItems(valueRows, STRATEGIES, 5).items[0];
    expect(row.actionDisplay).toBe("估值处于高分位");
    expect(row.actionExplain).toContain("70%");
    expect(row.actionLabel).toBe("减仓区间");
    expect(row.reason).toContain("估值分位 75.0%");
  });
});
