import { describe, expect, it } from "vitest";
import {
  baselineY,
  buildTrendGeometry,
  formatCompareValue,
  verdictOf
} from "../compareModel";
import type { CompareResult } from "@/api/products/compare";

const DOT_TOKENS = ["--chart-01", "--chart-02"];

const result: CompareResult = {
  kind: "fund",
  limits: { min: 2, max: 5 },
  basis: "absolute",
  columns: [
    { key: "A", name: "基金A" },
    { key: "B", name: "基金B" }
  ],
  trend: {
    range: "1Y",
    available: true,
    reason: null,
    series: [
      {
        key: "A",
        points: [
          ["2026-01-01", 100],
          ["2026-01-02", 101.24]
        ]
      },
      {
        key: "B",
        points: [
          ["2026-01-01", 100],
          ["2026-01-02", 98.5]
        ]
      }
    ]
  },
  blocks: [
    {
      key: "returns",
      title: "区间收益",
      layout: "table",
      caveats: [],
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
  ],
  caveats: ["「—」表示算不出，不是 0"]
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

  it("走势直接画服务端归一化到 100 的点，前端不二次归一", () => {
    const geo = buildTrendGeometry(result, DOT_TOKENS);
    expect(geo?.lines).toHaveLength(2);
    expect(geo?.lines[0].colorVar).toBe("var(--chart-01)");
    expect(geo?.lines[1].colorVar).toBe("var(--chart-02)");
    expect(baselineY(geo!)).toBeTypeOf("number");
  });

  it("不可用走势不画空曲线", () => {
    expect(
      buildTrendGeometry(
        {
          ...result,
          trend: { range: "1Y", available: false, reason: "无日线", series: [] }
        },
        DOT_TOKENS
      )
    ).toBeNull();
  });
});
