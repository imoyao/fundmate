import { describe, expect, it } from "vitest";

import { defaultFlowRange, toDateText } from "../flowRange";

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
