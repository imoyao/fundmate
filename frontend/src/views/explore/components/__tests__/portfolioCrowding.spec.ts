/**
 * 持仓拥挤度卡片契约（CNB `#37` / GitHub #967）。
 *
 * 钉的核心是「无身份不出现读数」与「无历史不画空图」两条：
 * - 匿名 / 无持仓时 value 必须是 null（不是 0，0 会被读成「超低温」）；
 * - has_history=false ⇒ 卡片显示「无历史」，而不是留一块空白让人以为图坏了。
 */
import { describe, it, expect } from "vitest";
import type { ThermometerCard } from "@/api/thermometers";
import {
  historyDisplayText,
  percentileText,
  toneOf
} from "../thermometerDisplay";

const card = (over: Partial<ThermometerCard> = {}): ThermometerCard => ({
  key: "portfolio_crowding",
  name: "持仓拥挤度",
  group: "portfolio",
  group_name: "我的持仓",
  description: "",
  signal: "",
  unit: "°",
  link: "",
  has_history: false,
  zone_scheme: "generic",
  bindable: false,
  value: null,
  level: "暂无数据",
  zone: "",
  zone_range: "",
  as_of: null,
  percentile: null,
  history_days: 0,
  history_from: null,
  delta_30d: null,
  trend: [],
  bound: { count: 0, names: [] },
  extra: {},
  ...over
});

describe("持仓拥挤度卡的空态", () => {
  it("匿名 / 无持仓：value=null ⇒ 无温度色、显示「暂无数据」", () => {
    const c = card();
    expect(c.value).toBeNull();
    expect(toneOf(c)).toBe("none");
    expect(c.level).toBe("暂无数据");
  });

  it("无历史指标：显示「无历史」，不画空图也不显示分位", () => {
    const c = card({ value: 62, zone: "高温", level: "高温" });
    expect(historyDisplayText(c)).toBe("无历史");
    expect(percentileText(c)).toBe("无历史");
  });

  it("0 是有效温度：value=0 仍走五档配色（不被当成空值）", () => {
    const c = card({ value: 0, zone: "超低温", level: "超低温" });
    expect(toneOf(c)).toBe("low");
  });
});
