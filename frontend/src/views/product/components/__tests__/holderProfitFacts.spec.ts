import { describe, expect, it } from "vitest";

import type { FundHolderProfitResult } from "@/api/products/fundEvidence";
import {
  feeTurnoverRows,
  holderFactRows,
  holderKpiCards,
  institutionTrendRows,
  returnCaliberRows,
  scaleFactRows
} from "../holderProfitFacts";

function fixture(
  overrides: Partial<FundHolderProfitResult> = {}
): FundHolderProfitResult {
  return {
    coverage: "available",
    available: true,
    period: "2026-06-30",
    institution_ratio: 46.5,
    manager_holding_range: "50~100万份",
    manager_holding_lower_wan: 50,
    profitable_investor_ratio: 71.5,
    weighted_avg_nav_profit_rate: 8.25,
    nav_growth_rate: 7.0,
    weighted_minus_time_pp: 1.25,
    weighted_gap_reason: null,
    alignment_disclosed: true,
    evidence_completeness: {
      covered: 4,
      total: 4,
      coverage: "available",
      missing: [],
      basis:
        "证据完备度 = 四项定期报告事实的已披露数 / 4，只描述数据覆盖，不是投资评分或建议",
      reason: null
    },
    basis: "基金层面公开披露口径",
    alignment_basis: "事实筛选",
    reason: null,
    holder_structure: {
      coverage: "available",
      available: true,
      period: "2026-06-30",
      institution_ratio: 46.5,
      retail_ratio: 53.5,
      manager_holding_ratio: null,
      employee_holding_ratio: 0.12,
      manager_holding: {
        period: "2026-06-30",
        range_text: "50~100万份",
        unit: "万份",
        lower_wan: 50,
        upper_wan: 100,
        manager_name: "李复用",
        source: "定期报告持有份额区间表",
        art_code: "A001"
      },
      manager_holding_reason:
        "基金经理个人自持比例未披露（定期报告仅按万份区间披露）",
      holder_accounts: 12345,
      avg_shares_per_account: 8900.5,
      employee_shares: 120000,
      profitable_investor_ratio: 71.5,
      reason: null,
      basis: "定期报告正文 §8"
    },
    profit_fees: {
      coverage: "available",
      available: true,
      period: "2026-06-30",
      period_profit: 12000000,
      realized_profit: 8000000,
      fair_value_change: 4000000,
      trading_fee_ratio: 0.08,
      fees: {
        available: true,
        complete: true,
        management_fee_pct: 1.2,
        custody_fee_pct: 0.2,
        sales_service_fee_pct: 0.4,
        total_operating_fee_pct: 1.8
      },
      actual_fees: {
        period: "2026-06-30",
        unit: "CNY",
        management_fee: 300000,
        custody_fee: 50000,
        sales_service_fee: 100000,
        trading_fee: 96000
      },
      weighted_avg_nav_profit_rate: 8.25,
      nav_growth_rate: 7.0,
      return_caliber_note: "资金加权与时间加权分列",
      scale_decomposition: {
        period: "2026-06-30",
        begin_net_assets_yi: 10.0,
        end_net_assets_yi: 12.0,
        period_profit_yuan: 12000000,
        net_subscription_implied_yi: 0.8,
        begin_shares: null,
        subscribe_shares: 1000,
        redeem_shares: 600,
        end_shares: null,
        net_share_change: 400,
        basis: "倒轧值",
        reason: null
      },
      trading_discipline: {
        period: "2026-06-30",
        stock_buy_cost: 5000000,
        stock_sell_income: 4500000,
        annualized_side_turnover_pct: 75.0,
        basis: "§7.3",
        reason: null
      },
      reason: null
    },
    fund_return_caliber: null,
    holding_layers: null,
    institution_trend: [
      {
        period: "2026-06-30",
        institution_ratio: 46.5,
        retail_ratio: 53.5,
        source: "periodic_report_metrics"
      },
      {
        period: "2025-12-31",
        institution_ratio: 40.0,
        retail_ratio: 60.0,
        source: "f10_cyrjg"
      }
    ],
    account_caliber_note:
      "本模块为基金层面公开披露口径，与用户账户已实现盈亏 / XIRR 分母不同",
    ...overrides
  };
}

describe("P6-3 基金详情页持有人与利润展示行", () => {
  it("经理自持只按万份区间展示，不折算精确占比", () => {
    const rows = holderFactRows(fixture());
    expect(rows.find(r => r.label === "基金经理自持区间")?.value).toBe(
      "50~100万份"
    );
    expect(rows.find(r => r.label === "基金经理自持")).toBeUndefined();
    expect(rows.find(r => r.label === "过去一年盈利投资者占比")?.value).toBe(
      "71.50%"
    );
  });

  it("资金加权差按百分点展示，缺数不填 0", () => {
    const rows = returnCaliberRows(fixture());
    expect(rows.find(r => r.label === "资金加权差（百分点）")?.value).toBe(
      "+1.25%"
    );
    const missing = returnCaliberRows(
      fixture({
        weighted_minus_time_pp: null,
        weighted_gap_reason: "缺其一不给资金加权差"
      })
    );
    expect(missing.find(r => r.label === "资金加权差（百分点）")?.value).toBe(
      "—"
    );
    expect(missing.find(r => r.label === "资金加权差（百分点）")?.hint).toBe(
      "缺其一不给资金加权差"
    );
  });

  it("规模三分解与费用换手分列年化费率快照与本期实际计提", () => {
    expect(
      scaleFactRows(fixture()).find(r => r.label === "净申赎倒轧（亿元）")
        ?.value
    ).toBe("0.8000");
    const fees = feeTurnoverRows(fixture());
    expect(fees.find(r => r.label === "合计运作费率（年化）")?.value).toBe(
      "1.80%"
    );
    expect(fees.find(r => r.label === "年化单边换手")?.value).toBe("75.00%");
  });

  it("机构占比趋势按旧→新排列，缺值宽度为 0", () => {
    const trend = institutionTrendRows(fixture());
    expect(trend.map(r => r.period)).toEqual(["2025-12-31", "2026-06-30"]);
    expect(trend[1].width).toBe("46.5%");
    expect(institutionTrendRows(fixture({ institution_trend: [] }))).toEqual(
      []
    );
  });

  it("无数据时所有行组为空，不伪造数字", () => {
    const empty = fixture({
      available: false,
      holder_structure: null,
      profit_fees: null,
      institution_trend: []
    });
    expect(holderFactRows(empty)).toEqual([]);
    expect(scaleFactRows(empty)).toEqual([]);
    expect(feeTurnoverRows(empty)).toEqual([]);
  });
});

describe("holderKpiCards：首屏 KPI 卡（2026-12-31 改版）", () => {
  it("六张卡齐全且口径与行函数同源", () => {
    const cards = holderKpiCards(fixture());
    expect(cards.map(c => c.label)).toEqual([
      "资金加权收益",
      "时间加权收益",
      "资金加权 − 时间加权",
      "净申赎倒轧（亿元）",
      "年化单边换手",
      "合计运作费率（年化）"
    ]);
    expect(cards[0].value).toBe("+8.25%");
    expect(cards[0].tone).toBe("is-up");
    expect(cards[3].value).toBe("0.80");
  });

  it("缺数用「—」占位并携带口径 hint，不填 0", () => {
    const cards = holderKpiCards(
      fixture({
        weighted_minus_time_pp: null,
        weighted_gap_reason: "缺其一不给资金加权差",
        profit_fees: null
      })
    );
    const gap = cards.find(c => c.label === "资金加权 − 时间加权");
    expect(gap?.value).toBe("—");
    expect(gap?.hint).toBe("缺其一不给资金加权差");
    expect(cards.find(c => c.label === "净申赎倒轧（亿元）")).toBeUndefined();
    expect(cards.find(c => c.label === "年化单边换手")).toBeUndefined();
    expect(cards.find(c => c.label === "合计运作费率（年化）")).toBeUndefined();
  });

  it("无数据时返回空数组", () => {
    // available 门在组件层（与 returnCaliberRows 同口径：行函数只判引用空），
    // available:false 但子块在场时仍产出卡片，由组件的 v-if 链兜底不渲染。
    expect(holderKpiCards(null)).toEqual([]);
  });
});
