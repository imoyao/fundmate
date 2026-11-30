/**
 * 账本页「数据同步」区块的展示口径（D140）。
 *
 * 只钉会**静默错位**的两处：
 * 1. 上游缺字段必须显示占位符，不能变成 0——「总负债 0.00」和「总负债 --」
 *    在账本页读起来是完全不同的两件事；
 * 2. 后端时间是不带时区的东八区墙钟，直接 `new Date()` 会按浏览器时区偏移，
 *    用户在海外打开会看到「上次同步」比实际早/晚几小时（不会报错，只会误导）。
 */
import { describe, it, expect } from "vitest";
import type { McpAccountSnapshotView, McpSyncCapability } from "@/api/mcp";
import {
  buildSyncMetrics,
  changeTextOf,
  formatAmount,
  formatSyncMoment,
  splitCapabilities
} from "../ledgerSyncModel";

const SNAPSHOT: McpAccountSnapshotView = {
  snapshot_date: "2026-11-30",
  as_of: "2026-11-30T18:20:03",
  available_funds: 8127.62,
  total_market_value: 21481,
  total_asset: 29608.62,
  total_liability: 0,
  local_market_value: 15181,
  local_position_count: 2,
  diff_market_value: 6300,
  confidence: "high"
};

describe("buildSyncMetrics", () => {
  it("没有快照时不出指标（页面走「还没同步过」空态，而不是 6 个 --）", () => {
    expect(buildSyncMetrics(null)).toEqual([]);
  });

  it("顺序固定：上游三项 → 负债 → 本地对照 → 差额", () => {
    expect(buildSyncMetrics(SNAPSHOT).map(item => item.key)).toEqual([
      "total-asset",
      "available-funds",
      "upstream-market",
      "liability",
      "local-market",
      "diff"
    ]);
  });

  it("缺字段保留 null（展示成占位符），不补 0", () => {
    const metrics = buildSyncMetrics({
      ...SNAPSHOT,
      available_funds: null,
      total_liability: null
    });
    const byKey = Object.fromEntries(
      metrics.map(item => [item.key, item.value])
    );
    expect(byKey["available-funds"]).toBeNull();
    expect(byKey["liability"]).toBeNull();
    expect(byKey["total-asset"]).toBe(29608.62);
  });

  it("只有差额带正负号：余额类加负号会被读成「欠钱」", () => {
    const metrics = buildSyncMetrics(SNAPSHOT);
    const signed = metrics.filter(item => item.signed).map(item => item.key);
    expect(signed).toEqual(["diff"]);
  });
});

describe("splitCapabilities", () => {
  const caps: McpSyncCapability[] = [
    {
      key: "position",
      label: "持仓对账",
      detail: "",
      status: "ready",
      tool: "a"
    },
    { key: "flows", label: "成交流水", detail: "", status: "ready", tool: "b" },
    {
      key: "pnl",
      label: "盈亏与收益",
      detail: "",
      status: "planned",
      tool: "c"
    }
  ];

  it("已接通与待接入分开，且保持后端给的顺序", () => {
    const { ready, planned } = splitCapabilities(caps);
    expect(ready.map(item => item.key)).toEqual(["position", "flows"]);
    expect(planned.map(item => item.key)).toEqual(["pnl"]);
  });
});

describe("formatSyncMoment", () => {
  it("截到分钟且不做时区换算（朴素东八区墙钟）", () => {
    expect(formatSyncMoment("2026-11-30T18:20:03")).toBe("2026-11-30 18:20");
  });

  it("空值返回空串（调用方自己用「还没有同步过」兜底）", () => {
    expect(formatSyncMoment(null)).toBe("");
  });
});

describe("changeTextOf", () => {
  it("正负分别说「增加 / 减少」，金额千分位", () => {
    expect(changeTextOf({ previous_as_of: null, total_asset: 9608.62 })).toBe(
      "较上次同步增加 ¥9,608.62"
    );
    expect(changeTextOf({ previous_as_of: null, total_asset: -1200 })).toBe(
      "较上次同步减少 ¥1,200.00"
    );
  });

  it("零变化与没有上一条快照都不编造一句话", () => {
    expect(changeTextOf({ previous_as_of: null, total_asset: 0 })).toBe("");
    expect(changeTextOf(null)).toBe("");
  });
});

describe("formatAmount", () => {
  it("确定性千分位（不依赖运行环境 Intl 数据）", () => {
    expect(formatAmount(1234567.8)).toBe("1,234,567.80");
    expect(formatAmount(0)).toBe("0.00");
  });
});
