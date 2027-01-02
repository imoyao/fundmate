import { describe, expect, it } from "vitest";
import {
  baselineY,
  buildTrendGeometry,
  COMPARE_RANGES,
  formatCompareValue,
  heatStyle,
  isPendingCell,
  mergeTrendCaveat,
  pendingColumnIndices,
  valueText,
  valueUnit,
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

  it("区间档包含「全部」（ALL），不是拿 5Y 冒充", () => {
    expect(COMPARE_RANGES.map(r => r.value)).toContain("ALL");
    expect(COMPARE_RANGES[COMPARE_RANGES.length - 1]).toEqual({
      label: "全部",
      value: "ALL"
    });
  });

  it("数值与单位拆开：文本事实不追加单位，缺数给「—」", () => {
    expect(valueText(12.345)).toBe("12.35");
    expect(valueUnit(12.345, "%")).toBe("%");
    expect(valueText("共管")).toBe("共管");
    // 文本事实自带语义，不拼单位
    expect(valueUnit("共管", "%")).toBe("");
    expect(valueText(null)).toBe("—");
    expect(valueUnit(null, "%")).toBe("");
  });

  it("重仓重叠热力底色只取 token，缺数不染色", () => {
    expect(heatStyle(null)).toEqual({});
    const style = heatStyle(80);
    expect(style.backgroundColor).toContain("color-mix");
    expect(style.backgroundColor).toContain("var(--cat-01)");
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

  it("切区间只替换「全部」历史说明，不重复追加旧 caveat", () => {
    const base = ["「—」表示缺数", "「全部」按可用历史展示；本地不足"];
    expect(mergeTrendCaveat(base, null)).toEqual(["「—」表示缺数"]);
    expect(mergeTrendCaveat(base, "「全部」以代表作可用历史展示")).toEqual([
      "「—」表示缺数",
      "「全部」以代表作可用历史展示"
    ]);
  });
});

describe("compareModel · 「准备中」pending 判据（#4305）", () => {
  const columns = [{ key: "A" }, { key: "B" }, { key: "C" }];

  it("pendingColumnIndices：按列 key 映射下标，未知 key 忽略，空输入零下标", () => {
    expect(pendingColumnIndices(columns, ["C", "A"])).toEqual([0, 2]);
    expect(pendingColumnIndices(columns, ["B"])).toEqual([1]);
    // key 不在列里（旧响应 / 换品类后残留）→ 不产出任何下标
    expect(pendingColumnIndices(columns, ["NOT_IN_COLUMNS"])).toEqual([]);
    expect(pendingColumnIndices(columns, [])).toEqual([]);
    expect(pendingColumnIndices([], ["A"])).toEqual([]);
  });

  it("isPendingCell：pending 列 + null 才算准备中；非 pending 列 null 是「确实没有」", () => {
    expect(isPendingCell(1, null, [1])).toBe(true);
    expect(isPendingCell(1, undefined, [1])).toBe(true);
    // 非 pending 列的 null 不算 pending（照常显「—」）
    expect(isPendingCell(0, null, [1])).toBe(false);
    expect(isPendingCell(1, null, [])).toBe(false);
    // pending 列已有值（或 0 / 空串）不算 pending
    expect(isPendingCell(1, 12.34, [1])).toBe(false);
    expect(isPendingCell(1, 0, [1])).toBe(false);
    expect(isPendingCell(1, "", [1])).toBe(false);
  });
});
