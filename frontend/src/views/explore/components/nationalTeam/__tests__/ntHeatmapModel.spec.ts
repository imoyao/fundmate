/**
 * 热力图稀疏日期刻度的判据：钉住「每列一个竖排日期挤成一团」的修复。
 */
import { describe, expect, it } from "vitest";

import {
  axisTickStep,
  cellStyle,
  isAxisTick,
  levelText
} from "../ntHeatmapModel";

describe("axisTickStep / isAxisTick", () => {
  it("约 6 个刻度：60/120/250 日分别每 10/20/42 列一个", () => {
    expect(axisTickStep(60)).toBe(10);
    expect(axisTickStep(120)).toBe(20);
    expect(axisTickStep(250)).toBe(42);
  });

  it("首列、末列恒显示，中间按步长显示", () => {
    expect(isAxisTick(0, 120)).toBe(true);
    expect(isAxisTick(119, 120)).toBe(true);
    expect(isAxisTick(20, 120)).toBe(true);
    expect(isAxisTick(1, 120)).toBe(false);
  });

  it("短窗口退化为每列都显示，不会漏掉日期", () => {
    expect(axisTickStep(3)).toBe(1);
    expect(isAxisTick(1, 3)).toBe(true);
  });
});

describe("cellStyle / levelText", () => {
  it("缺值走中性色 + 无数据文案", () => {
    expect(cellStyle(null)).toEqual({ background: "var(--border-light)" });
    expect(levelText(null)).toBe("无数据");
  });

  it("红申购 / 绿赎回的色系不串味", () => {
    expect(cellStyle(4)?.background).toContain("227, 79, 56");
    expect(cellStyle(-4)?.background).toContain("22, 160, 106");
  });
});
