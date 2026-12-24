import { describe, expect, it } from "vitest";
import {
  baselineY,
  buildTrendGeometry,
  formatCompareValue,
  normalizeSeries,
  verdictOf
} from "../compareModel";
import type { CompareResult } from "@/api/products/compare";

const DOT_TOKENS = ["--chart-01", "--chart-02"];

const result: CompareResult = {
  kind: "fund",
  basis: "absolute",
  columns: [
    { key: "A", name: "基金A" },
    { key: "B", name: "基金B" }
  ],
  trend: {
    series: [
      { key: "A", points: [["2026-01-01", 1.0], ["2026-01-02", 1.2]] },
      { key: "B", points: [["2026-01-01", 2.0], ["2026-01-02", 1.8]] }
    ]
  },
  blocks: [
    {
      key: "returns",
      title: "区间收益",
      layout: "table",
      rows: [
        {
          key: "ret_1y",
          label: "近1年",
          unit: "%",
          values: [20, 10, null],
          verdict: ["best", "close", null]
        }
      ]
    }
  ]
};

describe("compareModel（#1969）", () => {
  it("缺数一律「—」，不补 0", () => {
    expect(formatCompareValue(null, "%")).toBe("—");
    expect(formatCompareValue(undefined)).toBe("—");
    expect(formatCompareValue(12.345, "%")).toBe("12.35%");
    expect(formatCompareValue("共管")).toBe("共管");
  });

  it("verdict 只读服务端，不重抄方向表", () => {
    const row = result.blocks[0].rows![0];
    expect(verdictOf(row, 0)).toBe("best");
    expect(verdictOf(row, 1)).toBe("close");
    expect(verdictOf(row, 2)).toBeNull();
  });

  it("走势起点归一到 100，色值走 CSS 变量", () => {
    expect(normalizeSeries([["d1", 1], ["d2", 1.2]])).toEqual([
      ["d1", 100],
      ["d2", 119.99999999999999]
    ]);
    const geo = buildTrendGeometry(result, DOT_TOKENS);
    expect(geo?.lines).toHaveLength(2);
    expect(geo?.lines[0].colorVar).toBe("var(--chart-01)");
    expect(geo?.lines[1].colorVar).toBe("var(--chart-02)");
    expect(baselineY(geo!)).toBeTypeOf("number");
  });
});
