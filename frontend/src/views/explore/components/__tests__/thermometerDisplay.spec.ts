/**
 * 温度计卡片能力降级测试（#3571）。
 *
 * 钉的核心是「空图有解释」：能力声明（has_history / zone_scheme）必须决定
 * UI 形态，而不是靠 trend 空数组猜——本轮 #3568 空趋势图、#3570 伪档位
 * 都是没有能力声明导致长期静默。
 */
import { describe, it, expect } from "vitest";
import type { ThermometerCard } from "@/api/thermometers";
import {
  historyDisplayText,
  percentileText,
  sparkPoints
} from "../thermometerDisplay";

const card = (over: Partial<ThermometerCard> = {}): ThermometerCard => ({
  key: "x",
  name: "测试温度",
  group: "broad",
  group_name: "大盘",
  description: "",
  signal: "",
  unit: "°",
  link: "",
  has_history: true,
  zone_scheme: "generic",
  bindable: false,
  value: 50,
  level: "中温",
  zone: "中温",
  zone_range: "40~60",
  as_of: "2026-12-10",
  percentile: null,
  history_days: 30,
  history_from: "2026-10-01",
  delta_30d: null,
  trend: [40, 45, 50],
  bound: { count: 0, names: [] },
  extra: {},
  ...over
});

describe("historyDisplayText 能力降级", () => {
  it("无历史指标：显示「无历史」而非空白", () => {
    const c = card({ has_history: false, trend: [] });
    expect(historyDisplayText(c)).toBe("无历史");
    expect(percentileText(c)).toBe("无历史");
  });

  it("声明有历史但 trend 不足 2 点：历史暂不可用（不是「无历史」）", () => {
    expect(historyDisplayText(card({ trend: [] }))).toBe("历史暂不可用");
    expect(historyDisplayText(card({ trend: [50] }))).toBe("历史暂不可用");
  });

  it("可画时不返回文案（组件据此画 spark）", () => {
    expect(historyDisplayText(card({ trend: [40, 50] }))).toBeNull();
  });

  it("兼容后端旧 extra.no_history 标记", () => {
    expect(historyDisplayText(card({ extra: { no_history: true } }))).toBe(
      "无历史"
    );
  });
});

describe("sparkPoints", () => {
  it("无历史/单点不产出点串（空图有文案兜底）", () => {
    expect(sparkPoints([])).toBe("");
  });
});
