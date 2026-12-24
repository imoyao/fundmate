/**
 * #3718 黑马候选的展示口径：空值诚实、年化口径明确、代码归一。
 */
import { describe, expect, it } from "vitest";

import {
  annualizedClass,
  bareFundCode,
  formatAnnualized,
  formatDays,
  formatHealthFlags,
  formatPassedRatio,
  formatScale,
  formatScorePercentile,
  fundRoute,
  managerRoute
} from "../blackhorseDisplay";

describe("formatAnnualized：小数 → 任期年化回报", () => {
  it("正值带 + 号，负值与零不带", () => {
    expect(formatAnnualized(0.113)).toBe("+11.3%");
    expect(formatAnnualized(-0.008)).toBe("-0.8%");
    expect(formatAnnualized(0)).toBe("0.0%");
  });

  it("缺失与非有限值显示 —，不用 0 冒充业绩", () => {
    expect(formatAnnualized(null)).toBe("—");
    expect(formatAnnualized(undefined)).toBe("—");
    expect(formatAnnualized(Number.NaN)).toBe("—");
  });

  it("颜色语义跟随正负，缺失中性", () => {
    expect(annualizedClass(0.1)).toBe("bh-cell--up");
    expect(annualizedClass(-0.1)).toBe("bh-cell--down");
    expect(annualizedClass(null)).toBe("bh-cell--neutral");
    expect(annualizedClass(0)).toBe("bh-cell--neutral");
  });
});

describe("规模与任期展示", () => {
  it("规模缺失显示 —，有值带单位", () => {
    expect(formatScale(null)).toBe("—");
    expect(formatScale(12.345)).toBe("12.35 亿");
  });

  it("任期天数缺失或非正数显示 —", () => {
    expect(formatDays(null)).toBe("—");
    expect(formatDays(0)).toBe("—");
    expect(formatDays(1200)).toBe("1200 天");
  });
});

describe("透明度与健康度展示", () => {
  it("达标占比缺失时不冒充 0%", () => {
    expect(formatPassedRatio(null)).toBe("—");
    expect(formatPassedRatio(0.5)).toBe("50% 达标");
  });

  it("健康标签只陈述事实，缺失时明确写暂无数据", () => {
    expect(formatHealthFlags([])).toBe("暂无健康度数据");
    expect(formatHealthFlags(["近一年回撤较大"])).toBe("近一年回撤较大");
  });
});

describe("bareFundCode：展示与跳转统一用 6 位裸码", () => {
  it("兼容带后缀与纯裸码", () => {
    expect(bareFundCode("005682.OF")).toBe("005682");
    expect(bareFundCode("110011J.OF")).toBe("110011");
    expect(bareFundCode("005682")).toBe("005682");
  });

  it("缺失值不产生假代码", () => {
    expect(bareFundCode(null)).toBe("");
    expect(bareFundCode("")).toBe("");
  });
});

describe("fundRoute / managerRoute（经理名与代表作都能跳详情页）", () => {
  it("基金：裸码走 /fund/{code}，带后缀先归一", () => {
    expect(fundRoute("005682.OF")).toBe("/fund/005682");
    expect(fundRoute("110011J.OF")).toBe("/fund/110011");
    expect(fundRoute(null)).toBe("");
    expect(fundRoute("")).toBe("");
  });

  it("经理：mgr_code 是裸码，经理页 URL 用 MGR_ 命名空间", () => {
    expect(managerRoute("470da3d12666")).toBe("/manager/MGR_470da3d12666");
    expect(managerRoute("")).toBe("");
    expect(managerRoute(null)).toBe("");
    expect(managerRoute(undefined)).toBe("");
  });
});

describe("formatScorePercentile：黑马候选池的经理评分徽章", () => {
  it("有华泰综合百分位时带一位小数展示", () => {
    expect(formatScorePercentile({ overall_percent: 87.34 })).toBe(
      "综合 87.3%"
    );
    expect(formatScorePercentile({ overall_percent: 99.03 })).toBe(
      "综合 99.0%"
    );
  });

  it("没有评分时显示 —，不造 0 分", () => {
    expect(formatScorePercentile(null)).toBe("—");
    expect(formatScorePercentile(undefined)).toBe("—");
    expect(formatScorePercentile({})).toBe("—");
    expect(formatScorePercentile({ overall_percent: null })).toBe("—");
    expect(formatScorePercentile({ overall_percent: Number.NaN })).toBe("—");
  });
});
