import { describe, expect, it } from "vitest";
import type { FundDiagnosisResult } from "@/api/products";
import {
  benchmarkLayerViews,
  diagnosisSummary,
  feeLedgerLines,
  redeemLadderRows,
  scenarioView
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

  it("三层视图：不可用层渲染 reason，不渲染数字行", () => {
    const views = benchmarkLayerViews(base());
    expect(views.map(v => v.key)).toEqual([
      "position",
      "concentration",
      "tracking"
    ]);
    expect(views[0].lines[0]).toContain("股票仓位 85.00%");
    expect(views[0].lines[1]).toContain("+5.0pp");
    expect(views[1].lines.join(" ")).toContain("CR10 46.00%");
    expect(views[2].available).toBe(false);
    expect(views[2].lines).toEqual([]);
    expect(views[2].reason).toBe("基准序列不可用");
  });

  it("赎回阶梯与费用账：缺费率时显示原因而非 0", () => {
    const rows = redeemLadderRows(base());
    expect(rows.map(r => r.condition)).toEqual(["不足 7 天", "满 7 天"]);
    const lines = feeLedgerLines(base());
    expect(lines[0]).toContain("持有不足 7 天");
    expect(lines[0]).toContain("1.50%");
    expect(lines[1]).toContain("销售服务费率未入库");
    expect(lines[2]).toContain("年度持有成本无法计算");
  });

  it("情景分布：可用时给三条刻度与亏损概率", () => {
    const view = scenarioView(base());
    expect(view.available).toBe(true);
    expect(view.lines[0]).toContain("未来 60 个交易日（20 日块重采样）");
    expect(view.lines[0]).toContain("p5 -12.34%");
    expect(view.lines[0]).toContain("p50 1.20%");
    expect(view.lines[0]).toContain("p95 14.56%");
    expect(view.lines[1]).toBe("亏损概率 41.2%");
  });

  it("情景分布：不可用时给原因、不给数字（0 不冒充）", () => {
    const off = base();
    off.scenario.available = false;
    off.scenario.reason = "近一年日收益样本不足（99 < 240），不做情景外推";
    off.scenario.percentiles_pct = null;
    off.scenario.loss_probability_pct = null;
    const view = scenarioView(off);
    expect(view.available).toBe(false);
    expect(view.lines).toEqual([]);
    expect(view.reason).toContain("样本不足");
  });
});
