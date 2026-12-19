import { beforeEach, describe, expect, it, vi } from "vitest";
import type { DiagnosisData, EngineStrategyMeta } from "@/api/strategyEngine";

/**
 * 策略信号 feed 的三态（`docs/design/strategy-diagnosis-in-notifications.md` §4.1）。
 *
 * 最关键的一条：**失败不得退化成空态**——`emptyKind` 在 error 时必须是 `none`，
 * 否则页面会把「取不到」显示成「没有信号」。
 */

const mocks = vi.hoisted(() => ({
  getEngineDiagnosis: vi.fn(),
  getEngineStrategies: vi.fn()
}));

vi.mock("@/api/strategyEngine", () => ({
  getEngineDiagnosis: mocks.getEngineDiagnosis,
  getEngineStrategies: mocks.getEngineStrategies
}));

import { useStrategySignalFeed } from "../useStrategySignalFeed";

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

function diagnosis(items: DiagnosisData["items"]): {
  data: DiagnosisData;
  message: string;
} {
  return {
    data: { family_id: 1, holding_count: items.length, items },
    message: "ok"
  };
}

function row(action: "sell" | "watch" = "sell") {
  return {
    symbol: "004369",
    name: "交银优择 C",
    asset_type: "fund",
    sample_size: 260,
    as_of: "2026-12-17",
    data_sufficient: true,
    signals: [
      {
        strategy_code: "trend_following",
        symbol: "004369",
        action,
        state: "active",
        reason: "净值跌破慢线",
        metrics: {},
        as_of: "2026-12-17"
      }
    ]
  } as DiagnosisData["items"][number];
}

describe("useStrategySignalFeed", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.getEngineStrategies.mockResolvedValue({
      data: STRATEGIES,
      message: "ok"
    });
  });

  it("成功：条目带策略名，emptyKind=none", async () => {
    mocks.getEngineDiagnosis.mockResolvedValue(diagnosis([row("sell")]));
    const feed = useStrategySignalFeed(3);
    await feed.load();
    expect(feed.error.value).toBe(false);
    expect(feed.items.value).toHaveLength(1);
    expect(feed.items.value[0].strategyName).toBe("趋势跟踪");
    expect(feed.emptyKind.value).toBe("none");
  });

  it("诊断失败：error=true 且 emptyKind=none（不得伪装成空态）", async () => {
    mocks.getEngineDiagnosis.mockRejectedValue(new Error("timeout"));
    const feed = useStrategySignalFeed(3);
    await feed.load();
    expect(feed.error.value).toBe(true);
    expect(feed.items.value).toEqual([]);
    expect(feed.emptyKind.value).toBe("none");
  });

  it("响应无持仓：emptyKind=no-holdings", async () => {
    mocks.getEngineDiagnosis.mockResolvedValue(diagnosis([]));
    const feed = useStrategySignalFeed(3);
    await feed.load();
    expect(feed.items.value).toEqual([]);
    expect(feed.emptyKind.value).toBe("no-holdings");
  });

  it("全为 watch：emptyKind=no-signal（区别于无持仓）", async () => {
    mocks.getEngineDiagnosis.mockResolvedValue(diagnosis([row("watch")]));
    const feed = useStrategySignalFeed(3);
    await feed.load();
    expect(feed.items.value).toEqual([]);
    expect(feed.emptyKind.value).toBe("no-signal");
  });

  it("策略名接口失败不影响信号条目（名称回退 code）", async () => {
    mocks.getEngineDiagnosis.mockResolvedValue(diagnosis([row("sell")]));
    mocks.getEngineStrategies.mockRejectedValue(new Error("500"));
    const feed = useStrategySignalFeed(3);
    await feed.load();
    expect(feed.error.value).toBe(false);
    expect(feed.items.value[0].strategyName).toBe("trend_following");
  });

  it("重试成功后清除 error 并给出条目", async () => {
    mocks.getEngineDiagnosis
      .mockRejectedValueOnce(new Error("500"))
      .mockResolvedValueOnce(diagnosis([row("sell")]));
    const feed = useStrategySignalFeed(3);
    await feed.load();
    expect(feed.error.value).toBe(true);
    await feed.load();
    expect(feed.error.value).toBe(false);
    expect(feed.items.value).toHaveLength(1);
    expect(feed.emptyKind.value).toBe("none");
  });
});
