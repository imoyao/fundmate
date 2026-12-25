import { describe, expect, it } from "vitest";
import type { FundPerformanceResult } from "@/api/products";
import {
  fundDiagnosisConclusion,
  fundRadarDimensions,
  radarReady
} from "../fundDiagnosisModel";

function perf(
  overrides: Partial<FundPerformanceResult> = {}
): FundPerformanceResult {
  return {
    fund_kind: "fund",
    applicable: true,
    basis: "acc_nav",
    intervals: [],
    max_drawdown: -18.5,
    max_drawdown_basis: "fixed_3y",
    max_drawdown_window: "近3年",
    max_drawdown_as_of: null,
    volatility_1y: 20,
    as_of: "2026-12-24",
    source: "天天基金",
    peer_percentiles: {
      annual_return: 82,
      max_drawdown: 68,
      sharpe: 75,
      sortino: 65,
      win_rate: 71,
      annual_volatility: 64,
      return_drawdown_ratio: 60
    },
    current_drawdown: -3.2,
    ...overrides
  };
}

describe("fundRadarDimensions：五维分位映射", () => {
  it("按五维固定顺序产出，并聚合多指标均值", () => {
    const dims = fundRadarDimensions(perf());
    expect(dims.map(d => d.label)).toEqual([
      "收益能力",
      "抗风险",
      "性价比",
      "持有胜率",
      "稳定性"
    ]);
    expect(dims.map(d => d.score)).toEqual([82, 68, 70, 71, 62]);
    expect(radarReady(dims)).toBe(true);
  });

  it("缺分位的维度为 null，不补 0", () => {
    const dims = fundRadarDimensions(
      perf({
        peer_percentiles: {
          annual_return: 82,
          max_drawdown: 68,
          sharpe: 75
        }
      })
    );
    expect(dims.find(d => d.key === "win")?.score).toBeNull();
    expect(dims.find(d => d.key === "value")?.score).toBe(75);
    expect(radarReady(dims)).toBe(false);
  });

  it("货基 / 不可用 / 空分位一律全空", () => {
    expect(fundRadarDimensions(null).every(d => d.score === null)).toBe(true);
    expect(
      fundRadarDimensions(perf({ fund_kind: "money" })).every(
        d => d.score === null
      )
    ).toBe(true);
    expect(
      fundRadarDimensions(perf({ applicable: false })).every(
        d => d.score === null
      )
    ).toBe(true);
    expect(
      fundRadarDimensions(perf({ peer_percentiles: null })).every(
        d => d.score === null
      )
    ).toBe(true);
  });
});

describe("fundDiagnosisConclusion：一句话结论", () => {
  it("指出最高与最低维度，并复述当前回撤", () => {
    const dims = fundRadarDimensions(perf());
    const text = fundDiagnosisConclusion(perf(), dims);
    expect(text).toContain("收益能力位于同类前列");
    expect(text).toContain("稳定性位于同类中上");
    expect(text).toContain("较区间高点回撤 3.20%");
  });

  it("当前接近新高时明确说出来", () => {
    const dims = fundRadarDimensions(perf());
    const text = fundDiagnosisConclusion(
      perf({ current_drawdown: 0 }),
      dims
    );
    expect(text).toContain("接近区间新高");
  });

  it("可用维度不足 3 个时不下结论", () => {
    const dims = fundRadarDimensions(
      perf({ peer_percentiles: { annual_return: 80, max_drawdown: 60 } })
    );
    expect(fundDiagnosisConclusion(perf(), dims)).toContain("样本不足");
  });
});
