/**
 * 经理横向对比展示模型（#1945）：纯函数判据。
 *
 * 钉住的是「写错了不会报错、只会显示成另一个数/另一句话」的几件事：
 * - 缺数一律「—」，不补 0；
 * - 指标方向来自后端 `metric_directions`，不重抄；
 * - 已选经理的增删与上限（≤4），1 位时不发请求；
 * - 风格漂移摘要区分「有序列 / 无序列 / 未切换」；
 * - 重仓重叠口径不可比时给原因而不是 0。
 */
import { describe, expect, it } from "vitest";
import {
  DASH,
  bareCode,
  canCompare,
  columnFacts,
  compareMetricRows,
  driftSummary,
  hasCompareData,
  metricBarPercent,
  overlapSummary,
  percentileText,
  representativeView,
  toggleManagerCode
} from "../managerCompareModel";
import type {
  ManagerCompareColumn,
  ManagerCompareResult
} from "@/api/products/managerCompare";

function column(
  over: Partial<ManagerCompareColumn> = {}
): ManagerCompareColumn {
  return {
    mgr_code: "a1",
    name: "甲",
    company: "易方达",
    mgr_type: "权益",
    fund_count: 5,
    sum_scale: 300,
    scale_display: {
      text: "300.00 亿元",
      value: 300,
      unit: "亿元",
      basis: "em_yi"
    },
    best_return: 43.59,
    best_return_display: { text: "+43.59%", value: 43.59, basis: "em_tenure" },
    tenure_display: { years: 14, text: "14 年", basis: "em_days_derived" },
    representative: {
      fund_code: "005827",
      fund_name: "优质企业",
      fund_type: "混合型",
      start_date: "2012-09-28",
      tenure_days: 4800,
      annualized_return: 0.113,
      is_co_managed: false,
      is_classic: true,
      basis: "在任满1年"
    },
    holding_basis: "top10",
    holding_basis_label: "前十大（季报）",
    report_period: "2026Q3",
    total_ratio: 62.4,
    style_labels: [
      {
        dim: "concentration",
        key: "concentration_high",
        label: "持仓高集中",
        basis: ""
      }
    ],
    style_drift: {
      available: true,
      reason: null,
      fund_code: "005827",
      point_count: 3,
      first_period: "2026-08-31",
      latest_period: "2026-10-31",
      first_dominant: "大盘成长",
      latest_dominant: "小盘价值",
      switch_count: 1,
      switched: true,
      series: [{ stat_date: "2026-10-31", dominant: "小盘价值" }]
    },
    risk: {
      as_of: "2026-12-22",
      fund_type_id: 1,
      window_label: "近3年",
      sample_points: 700,
      basis: "acc_nav",
      metrics: { annual_return: 12.5, shapre: null, sharpe: 0.68 }
    },
    peer_percentiles: { sharpe: 80 },
    ...over
  };
}

describe("bareCode", () => {
  it("剥 MGR_ 前缀并统一小写", () => {
    expect(bareCode("MGR_4202A53A90FB")).toBe("4202a53a90fb");
    expect(bareCode(" 4202A53A90FB ")).toBe("4202a53a90fb");
  });

  it("空串 / null 返回空串（不当成有效经理）", () => {
    expect(bareCode("")).toBe("");
    expect(bareCode(null)).toBe("");
  });
});

describe("toggleManagerCode / canCompare", () => {
  it("已选中的再点一次即移除", () => {
    expect(toggleManagerCode(["a1", "b2"], "A1")).toEqual({
      codes: ["a1", "b2"].filter(x => x !== "a1"),
      reason: ""
    });
  });

  it("超过 4 位时拒绝并给原因（不静默截断）", () => {
    const res = toggleManagerCode(["a", "b", "c", "d"], "e");
    expect(res.codes).toEqual(["a", "b", "c", "d"]);
    expect(res.reason).toContain("4");
  });

  it("1 位不够发请求，2–4 位可以", () => {
    expect(canCompare(["a"])).toBe(false);
    expect(canCompare(["a", "b"])).toBe(true);
    expect(canCompare(["a", "b", "c", "d"])).toBe(true);
  });
});

describe("compareMetricRows", () => {
  it("缺数一律「—」，不补 0", () => {
    const rows = compareMetricRows([column(), column({ risk: null })], {});
    const sharpe = rows.find(r => r.key === "sharpe");
    expect(sharpe?.cells).toEqual(["0.68", DASH]);
  });

  it("百分比指标带 %，非百分比不带", () => {
    const rows = compareMetricRows([column()], {});
    expect(rows.find(r => r.key === "annual_return")?.cells[0]).toBe("12.50%");
    expect(rows.find(r => r.key === "sharpe")?.cells[0]).toBe("0.68");
  });

  it("方向来自后端 metric_directions（波动率越小越好 → false）", () => {
    const rows = compareMetricRows([column()], {
      annual_volatility: false,
      sharpe: true
    });
    expect(rows.find(r => r.key === "annual_volatility")?.higherBetter).toBe(
      false
    );
    expect(rows.find(r => r.key === "sharpe")?.higherBetter).toBe(true);
  });

  it("方向缺省时按越高越好（与后端缺省同口径）", () => {
    const rows = compareMetricRows([column()], {});
    expect(rows.find(r => r.key === "sharpe")?.higherBetter).toBe(true);
  });
});

describe("percentileText", () => {
  it("分位 → 同类前 X%", () => {
    expect(percentileText(80)).toBe("同类前 20%");
  });

  it("缺分位显示「—」", () => {
    expect(percentileText(null)).toBe(DASH);
    expect(percentileText(undefined)).toBe(DASH);
  });
});

describe("representativeView", () => {
  it("年化是小数口径 → 乘 100 并带符号", () => {
    const view = representativeView(column());
    expect(view.annualizedText).toBe("+11.30%");
    expect(view.tenureText).toBe("13.2 年");
    expect(view.hasFund).toBe(true);
  });

  it("没有代表作时全部「—」且 hasFund=false", () => {
    const view = representativeView(column({ representative: null }));
    expect(view.hasFund).toBe(false);
    expect(view.annualizedText).toBe(DASH);
    expect(view.tenureText).toBe(DASH);
  });
});

describe("columnFacts", () => {
  it("规模/资历缺数一律「—」", () => {
    const facts = columnFacts(
      column({
        scale_display: null,
        tenure_display: null,
        fund_count: 0,
        best_return_display: null
      })
    );
    expect(facts).toEqual({
      scaleText: DASH,
      tenureText: DASH,
      fundCountText: DASH,
      bestReturnText: DASH
    });
  });

  it("有值就按后端展示档直出（前端不换算）", () => {
    const facts = columnFacts(column());
    expect(facts.scaleText).toBe("300.00 亿元");
    expect(facts.fundCountText).toBe("5 只");
  });
});

describe("driftSummary", () => {
  it("切换过 → 「A → B」+ 切换次数", () => {
    const summary = driftSummary(column().style_drift);
    expect(summary.available).toBe(true);
    expect(summary.headline).toBe("大盘成长 → 小盘价值");
    expect(summary.detail).toContain("切换 1 次");
  });

  it("未切换 → 「维持 B」，不报切换次数", () => {
    const drift = {
      ...column().style_drift,
      switched: false,
      latest_dominant: "大盘成长",
      switch_count: 0
    };
    const summary = driftSummary(drift);
    expect(summary.headline).toBe("维持 大盘成长");
    expect(summary.detail).not.toContain("切换");
  });

  it("不可用时把原因当 headline（不写「—」让用户猜）", () => {
    const summary = driftSummary({
      ...column().style_drift,
      available: false,
      reason: "该基金暂无风格箱序列"
    });
    expect(summary.available).toBe(false);
    expect(summary.headline).toBe("该基金暂无风格箱序列");
  });

  it("null 输入降级为一句空态", () => {
    expect(driftSummary(null).available).toBe(false);
  });
});

describe("overlapSummary", () => {
  it("口径不同 → 不可比并给原因，数值不假装成 0", () => {
    const summary = overlapSummary({
      mgr_code_a: "a1",
      mgr_code_b: "b2",
      available: false,
      reason: "披露口径不同（top10 / full）"
    });
    expect(summary.available).toBe(false);
    expect(summary.reason).toContain("口径");
    expect(summary.text).toBe("");
  });

  it("可比时给共同重仓数与两个口径", () => {
    const summary = overlapSummary({
      mgr_code_a: "a1",
      mgr_code_b: "b2",
      available: true,
      common_count: 3,
      jaccard: 0.4,
      weighted_overlap: 12.3,
      common_holdings: [
        {
          stock_code: "000001",
          stock_name: "贵州茅台",
          ratio_a: 8,
          ratio_b: 5,
          min_ratio: 5
        }
      ]
    });
    expect(summary.text).toContain("共同重仓 3 只");
    expect(summary.text).toContain("12.30%");
    expect(summary.commonHoldings[0].name).toBe("贵州茅台");
  });

  it("零共同重仓时明说不重叠（不是缺数）", () => {
    const summary = overlapSummary({
      mgr_code_a: "a1",
      mgr_code_b: "b2",
      available: true,
      common_count: 0,
      jaccard: 0,
      weighted_overlap: 0,
      common_holdings: []
    });
    expect(summary.text).toBe("无共同重仓");
  });
});

describe("metricBarPercent / hasCompareData", () => {
  it("条宽按行内最大值归一，缺数 0", () => {
    expect(metricBarPercent(10, 20)).toBe(50);
    expect(metricBarPercent(null, 20)).toBe(0);
    expect(metricBarPercent(30, 0)).toBe(0);
  });

  it("不足 2 位经理时视为没有对比数据", () => {
    const data = { managers: [column()] } as unknown as ManagerCompareResult;
    expect(hasCompareData(data)).toBe(false);
    expect(hasCompareData(null)).toBe(false);
  });
});
