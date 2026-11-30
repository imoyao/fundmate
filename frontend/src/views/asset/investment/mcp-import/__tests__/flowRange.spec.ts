import { describe, expect, it } from "vitest";

import { defaultFlowRange, rangePresets, toDateText } from "../flowRange";

describe("toDateText", () => {
  it("月份与日期补零（1 月 5 日不能写成 1-5）", () => {
    expect(toDateText(new Date(2026, 0, 5))).toBe("2026-01-05");
  });

  it("两位月日原样", () => {
    expect(toDateText(new Date(2026, 11, 31))).toBe("2026-12-31");
  });
});

describe("defaultFlowRange", () => {
  it("起点是今年 1 月 1 日，终点是「今天」", () => {
    expect(defaultFlowRange(new Date(2026, 10, 29))).toEqual([
      "2026-01-01",
      "2026-11-29"
    ]);
  });

  it("1 月 1 日当天：起止同一天（不能出现倒序区间）", () => {
    expect(defaultFlowRange(new Date(2026, 0, 1))).toEqual([
      "2026-01-01",
      "2026-01-01"
    ]);
  });

  it("跨年边界：12 月 31 日仍落在今年内", () => {
    expect(defaultFlowRange(new Date(2026, 11, 31))).toEqual([
      "2026-01-01",
      "2026-12-31"
    ]);
  });
});

describe("rangePresets", () => {
  it("三项都以今天为终点，第一项是「今年」", () => {
    const presets = rangePresets(new Date(2026, 10, 30));
    expect(presets.map(item => item.label)).toEqual([
      "今年",
      "近 3 个月",
      "近 1 个月"
    ]);
    expect(presets[0].range).toEqual(["2026-01-01", "2026-11-30"]);
    expect(presets[1].range).toEqual(["2026-08-30", "2026-11-30"]);
    expect(presets[2].range).toEqual(["2026-10-30", "2026-11-30"]);
  });

  it("跨月收日：5 月 31 日往前 3 个月落在 2 月末，不溢出到 3 月", () => {
    const presets = rangePresets(new Date(2026, 4, 31));
    expect(presets[1].range).toEqual(["2026-02-28", "2026-05-31"]);
  });

  it("跨年：1 月 15 日往前 1 个月落在去年 12 月", () => {
    const presets = rangePresets(new Date(2026, 0, 15));
    expect(presets[2].range).toEqual(["2025-12-15", "2026-01-15"]);
  });
});
