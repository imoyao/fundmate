import { describe, expect, it } from "vitest";
import type { FundDiagnosisResult } from "@/api/products";
import {
  benchmarkBarViews,
  diagnosisSummary,
  diagnosisTabs,
  feeLedgerView,
  redeemLadderRows,
  scenarioBandView,
  trackingLayerView
} from "../diagnosisModel";

const meta = {
  available: true,
  reason: null,
  source: "test",
  as_of: "2026-12-22",
  age_note: null
};

function base(): FundDiagnosisResult {
  return {
    fund_code: "000001",
    fund_name: "测试基金",
    as_of: "2026-12-22",
    disclaimer: "客观参考，非投资建议",
    risk_snapshot: {
      ...meta,
      sharpe: 1.2,
      max_drawdown: -12.3,
      annual_return: 8.5,
      annual_volatility: 15.2,
      tracking_error_annual: 6.1,
      information_ratio: 0.4,
      risk_window: "近3年",
      sample_points: 700,
      basis: "acc_nav"
    },
    red_flags: {
      ...meta,
      items: [
        {
          id: "RF1",
          level: "high",
          title: "基金经理近期变更",
          detail: "近 180 天内经理变动",
          checkup_label: "在管经理任期较短",
          evidence: null
        }
      ],
      label_mapping: {},
      unavailable_checks: []
    },
    benchmark_deviation: {
      ...meta,
      benchmark: {
        code: "885001.WI",
        name: "万得偏股混合型基金指数",
        matched_by: "偏股混合",
        available: true,
        reason: null,
        contract_text: "沪深300指数收益率×95%+银行活期存款×5%"
      },
      layers: {
        position: {
          ...meta,
          fund_equity_pct: 85,
          benchmark_equity_pct: 80,
          deviation_pct: 5,
          verdict: "贴近基准参考"
        },
        concentration: {
          ...meta,
          fund_cr10_pct: 46,
          benchmark_cr10_ref_pct: 25,
          deviation_pct: 21,
          verdict: "高于宽基参考 21.0pp（个股集中度更高）",
          basis_label: "季报前十大",
          report_period: "2026Q3"
        },
        tracking: {
          ...meta,
          available: false,
          reason: "基准序列不可用"
        }
      }
    },
    fee_ledger: {
      ...meta,
      purchase: [
        { start_quota: 0, end_quota: null, rate: 0.015, fee_amount: null }
      ],
      redeem: [
        { start_day: 0, end_day: 7, rate: 0.015 },
        { start_day: 7, end_day: null, rate: 0 }
      ],
      short_term_redeem: {
        ...meta,
        threshold_days: 7,
        rate: 0.015,
        applies: true
      },
      ac_balance: {
        ...meta,
        available: false,
        reason: "销售服务费率未入库，无法计算 A/C 份额持有成本平衡天数",
        purchase_fee_rate: 0.015,
        service_fee_annual_rate: null,
        balance_days: null
      },
      annual_cost: {
        ...meta,
        available: false,
        reason: "管理费/托管费/销售服务费未完整入库，年度持有成本无法计算",
        management_fee: null,
        management_fee_pct: null,
        custody_fee: null,
        custody_fee_pct: null,
        sales_service_fee: null,
        sales_service_fee_pct: null,
        total_annual_rate: null,
        total_annual_rate_pct: null
      }
    },
    scenario: {
      ...meta,
      block_days: 20,
      horizon_days: 60,
      simulations: 500,
      sample_returns: 243,
      percentiles_pct: { p5: -12.34, p50: 1.2, p95: 14.56 },
      loss_probability_pct: 41.2,
      caveats: ["历史分布外推"]
    },
    caveats: ["口径声明"]
  };
}

describe("diagnosisModel", () => {
  it("摘要：有红旗时给数量与第一条标题", () => {
    const summary = diagnosisSummary(base());
    expect(summary.count).toBe(1);
    expect(summary.text).toContain("基金经理近期变更");
  });

  it("摘要：无红旗与不可用分别给出不同文案", () => {
    const empty = base();
    empty.red_flags.items = [];
    expect(diagnosisSummary(empty).text).toBe("未触发本地可算红旗信号");
    const off = base();
    off.red_flags.available = false;
    off.red_flags.reason = "数据缺失";
    expect(diagnosisSummary(off).text).toBe("数据缺失");
  });
});

describe("diagnosisModel · 四段 IA 视图（#1941）", () => {
  it("双条模型：两层共用同一标尺，缺数的层给 reason 不出条", () => {
    const bars = benchmarkBarViews(base());
    expect(bars.map(b => b.key)).toEqual(["position", "concentration"]);
    // 仓位 85 vs 80 → 同一 scale（max×1.15 向上取整到 100 内）
    expect(bars[0].fundText).toBe("85.00%");
    expect(bars[0].refText).toBe("80.00%");
    expect(bars[0].fundWidthPct).toBeGreaterThan(bars[0].refWidthPct);
    expect(bars[0].deviationText).toBe("+5.0pp");
    // 两层各自算标尺：CR10 46 vs 25 → 标尺 53（46*1.15=52.9）
    expect(bars[1].scalePct).toBe(53);
    expect(bars[1].fundWidthPct).toBeCloseTo(86.79, 1);
    // 不可用层的模型：不带数字
    const layers = base();
    layers.benchmark_deviation.layers.position.available = false;
    layers.benchmark_deviation.layers.position.reason = "缺股票仓位";
    const off = benchmarkBarViews(layers)[0];
    expect(off.available).toBe(false);
    expect(off.fundWidthPct).toBe(0);
    expect(off.fundText).toBe("—");
    expect(off.reason).toBe("缺股票仓位");
  });

  it("双条模型：参考线落点 = 基准参考在同一标尺上的位置", () => {
    const bars = benchmarkBarViews(base());
    expect(bars[0].refMarkerPct).toBe(bars[0].refWidthPct);
    // 参考线落在本基金条内（75 vs 80 之类，直接比位置）
    expect(bars[0].refMarkerPct).toBeLessThan(bars[0].fundWidthPct);
    expect(bars[1].refMarkerPct).toBeLessThan(bars[1].fundWidthPct);
  });

  it("双条模型：仓位为 0 时仍给出有效宽度（不把 0 当缺失）", () => {
    const data = base();
    data.benchmark_deviation.layers.position.fund_equity_pct = 0;
    data.benchmark_deviation.layers.position.benchmark_equity_pct = 0;
    const bar = benchmarkBarViews(data)[0];
    expect(bar.fundText).toBe("0.00%");
    expect(bar.fundWidthPct).toBe(0);
    expect(bar.refWidthPct).toBe(0);
    expect(bar.scalePct).toBe(100);
  });

  it("超额层 KPI：可用时三格，不可用时只给原因", () => {
    const view = trackingLayerView(base());
    expect(view.available).toBe(false);
    expect(view.kpis).toEqual([]);
    expect(view.reason).toBe("基准序列不可用");

    const on = base();
    on.benchmark_deviation.layers.tracking = {
      ...meta,
      available: true,
      tracking_error_annual: 6.1,
      information_ratio: 0.42,
      excess_return: 3.5,
      interval_excess_pct: 2.25
    };
    const v2 = trackingLayerView(on);
    expect(v2.available).toBe(true);
    expect(v2.kpis.map(k => k.label)).toEqual([
      "年化跟踪误差",
      "信息比率",
      "年化超额"
    ]);
    expect(v2.kpis[1].value).toBe("0.42");
    expect(v2.intervalExcessText).toBe("+2.25pp");
  });

  it("情景分布三点标尺：可用时给刻度位置，不可用时全 null", () => {
    const view = scenarioBandView(base());
    expect(view.available).toBe(true);
    expect(view.p5Text).toBe("-12.34%");
    expect(view.p50Text).toBe("1.20%");
    expect(view.p95Text).toBe("14.56%");
    expect(view.lossProbabilityText).toBe("41.2%");
    expect(view.paramsText).toContain("未来 60 个交易日");
    expect(view.paramsText).toContain("20 日块重采样");
    expect(view.paramsText).toContain("500 条路径");
    // 刻度在 0~100 内且 p5 < p50 < p95
    expect(view.p5LeftPct!).toBeLessThan(view.p50LeftPct!);
    expect(view.p50LeftPct!).toBeLessThan(view.p95LeftPct!);
    expect(view.spanWidthPct!).toBeGreaterThan(0);
    // 正文只留第一条 caveat，其余口径 + age_note 进问号（信息不丢）
    expect(view.caveat).toBe("历史分布外推");
    const extra = base();
    extra.scenario.caveats = ["历史分布外推", "分布漂移时结论失效"];
    extra.scenario.age_note = "基于最近一年日收益的块重采样";
    const v3 = scenarioBandView(extra);
    expect(v3.caveat).toBe("历史分布外推");
    expect(v3.caveatTip).toContain("分布漂移时结论失效");
    expect(v3.caveatTip).toContain("基于最近一年日收益的块重采样");
    expect(view.caveatTip).toBeNull();

    const off = base();
    off.scenario.available = false;
    off.scenario.reason = "样本不足";
    off.scenario.percentiles_pct = null;
    const v2 = scenarioBandView(off);
    expect(v2.available).toBe(false);
    expect(v2.p5LeftPct).toBeNull();
    expect(v2.spanWidthPct).toBeNull();
    expect(v2.p5Text).toBe("—");
    expect(v2.lossProbabilityText).toBe("—");
    expect(v2.reason).toBe("样本不足");
  });

  it("费用账视图：阶梯 + 7 天惩罚 + A/C + 年度成本逐项给，缺数「—」带原因", () => {
    const view = feeLedgerView(base());
    expect(view.available).toBe(true);
    expect(view.ladder.map(r => r.condition)).toEqual(["不足 7 天", "满 7 天"]);
    expect(view.penaltyCondition).toBe("不足 7 天");
    expect(view.penaltyText).toBe("1.50%");
    expect(view.acBalanceText).toBe("—");
    expect(view.acBalanceReason).toContain("销售服务费率未入库");
    expect(view.annualTotalText).toBe("—");
    expect(view.annualReason).toContain("年度持有成本无法计算");
    // 年度成本三行即使缺数也照渲染（补「—」，不删行）
    expect(view.annualRows.map(r => r.label)).toEqual([
      "管理费",
      "托管费",
      "销售服务费"
    ]);
    expect(view.annualRows.every(r => r.value === "—")).toBe(true);
  });

  it("赎回阶梯：按持有期升序，条件文案用区间（下界含、上界不含）", () => {
    const rows = redeemLadderRows(base());
    expect(rows.map(r => r.condition)).toEqual(["不足 7 天", "满 7 天"]);
    expect(rows.map(r => r.rate)).toEqual(["1.50%", "0.00%"]);
  });

  it("费用账视图：无费率时整块不可用，给了 reason", () => {
    const off = base();
    off.fee_ledger.available = false;
    off.fee_ledger.reason = "暂无申购/赎回费率数据";
    const view = feeLedgerView(off);
    expect(view.available).toBe(false);
    expect(view.reason).toBe("暂无申购/赎回费率数据");
    expect(view.ladder).toEqual([]);
  });

  it("四段标签条：段集合固定、四段可用性与后端一致", () => {
    const tabs = diagnosisTabs(base());
    expect(tabs.map(t => t.key)).toEqual([
      "flags",
      "deviation",
      "fee",
      "scenario"
    ]);
    expect(tabs.map(t => t.label)).toEqual([
      "红旗信号",
      "偏离三层",
      "持有成本",
      "情景分布"
    ]);
    expect(tabs.every(t => t.available)).toBe(true);
    expect(diagnosisTabs(null).every(t => t.available === false)).toBe(true);

    const off = base();
    off.scenario.available = false;
    expect(diagnosisTabs(off)[3].available).toBe(false);
  });
});
