/**
 * 股票仓位文案口径（源 GitHub imoyao/fundmate#3700）。
 *
 * 钉两条最容易「写错了没人发现」的口径：
 * 1. 报告期必须跟着值一起出现（仓位是季报快照，光给百分比会被读成当下持仓）；
 * 2. 缺失 ≠ 0%（部分 QDII / ETF 联接无行业配置数据，显示 0% 是编造数据）。
 */
import { describe, it, expect } from "vitest";
import { formatEquityPositionText } from "../fundPositionFormat";

describe("formatEquityPositionText：股票仓位文案", () => {
  it("值与报告期一起念", () => {
    expect(formatEquityPositionText(76.43, "2026Q2")).toBe("76.43%（2026Q2）");
    expect(formatEquityPositionText(2.02, "2026Q1")).toBe("2.02%（2026Q1）");
  });

  it("缺报告期时只给值，不拼空括号", () => {
    expect(formatEquityPositionText(76.43, null)).toBe("76.43%");
    expect(formatEquityPositionText(76.43, undefined)).toBe("76.43%");
  });

  it("缺失 → null（调用方显示「—」，绝不显示 0%）", () => {
    expect(formatEquityPositionText(null, "2026Q2")).toBeNull();
    expect(formatEquityPositionText(undefined, undefined)).toBeNull();
  });

  it("非法值 → null（NaN / 负数不渲染成百分比）", () => {
    expect(formatEquityPositionText(Number.NaN, "2026Q2")).toBeNull();
    expect(formatEquityPositionText(-1, "2026Q2")).toBeNull();
  });

  it("0% 是合法值（清仓后的真实仓位，不是缺失）", () => {
    expect(formatEquityPositionText(0, "2026Q2")).toBe("0.00%（2026Q2）");
  });
});
