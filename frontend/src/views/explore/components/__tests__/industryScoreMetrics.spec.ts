/**
 * 「本周值得投」行业投资分展示口径测试（中欧财富/qiangungun guide）。
 *
 * 重点钉住语义纪律：投资分是「高=相对更值得投」，不是估值温度——
 * 展示层不得反转成 100-score、不得套温度档色标、不得把缺失当 0 分。
 */
import { describe, it, expect } from "vitest";
import {
  formatChange,
  formatScore,
  historyText,
  scoreInkVar
} from "../industryScoreMetrics";

describe("formatScore", () => {
  it("投资分原样取整数，不反转成温度", () => {
    expect(formatScore(64)).toBe("64");
    expect(formatScore(51)).toBe("51");
    expect(formatScore(0)).toBe("0"); // 0 分是有效值，不是缺失
    expect(formatScore(100)).toBe("100");
  });

  it("缺失/NaN 降级为 —，不冒充 0 分", () => {
    expect(formatScore(null)).toBe("—");
    expect(formatScore(Number.NaN)).toBe("—");
  });
});

describe("formatChange", () => {
  it("有值带符号，0 与缺失不显示", () => {
    expect(formatChange(4)).toBe("+4 分");
    expect(formatChange(-3)).toBe("-3 分");
    expect(formatChange(0)).toBe("");
    expect(formatChange(null)).toBe("");
  });
});

describe("scoreInkVar", () => {
  it("只看上游建议文案，不做温度档映射", () => {
    expect(scoreInkVar("推荐")).toBe("--brand-ink");
    expect(scoreInkVar("看好")).toBe("--brand-ink");
    expect(scoreInkVar("中性")).toBe("--text-primary");
    expect(scoreInkVar("谨慎")).toBe("--text-secondary");
  });
});

describe("historyText", () => {
  it("不足 2 天不出趋势承诺", () => {
    expect(historyText(1)).toBe("");
    expect(historyText(0)).toBe("");
    expect(historyText(3)).toBe("已累积 3 天");
  });
});
