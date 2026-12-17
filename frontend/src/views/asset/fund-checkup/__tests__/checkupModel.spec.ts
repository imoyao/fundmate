import { describe, expect, it } from "vitest";

import type {
  FundCheckupData,
  FundCheckupItem
} from "@/api/products/fundCheckup";
import {
  DASH,
  filterByLabels,
  formatPercentile,
  formatRate,
  formatScale,
  groupItems,
  paginate
} from "../checkupModel";

/**
 * 自选体检口径回归网（2026-12-17 重构）。
 * 钉死四条易被顺手改错的口径：
 * 1. 后端 metrics 已是百分数，formatRate 不得再乘 100（旧组件显示 +535.3% 的 bug）；
 * 2. null/非数一律降级「—」，不编造 0；
 * 3. 分组：「数据不足」不算异常，只进折叠区；
 * 4. 分页与筛选是纯派生，不重打接口。
 */

function item(over: Partial<FundCheckupItem> = {}): FundCheckupItem {
  return {
    symbol: "000001",
    fund_name: "测试基金",
    source: "holding",
    data_status: "ok",
    metrics: {
      sharpe: null,
      annual_return: null,
      max_drawdown: null,
      current_drawdown: null
    },
    peer_percentile: {},
    scale: null,
    managers: [],
    labels: [],
    abnormal_labels: [],
    is_abnormal: false,
    ...over
  };
}

describe("formatRate", () => {
  it("百分数直接显示，不乘 100", () => {
    expect(formatRate(5.35)).toBe("+5.3%");
    expect(formatRate(-22.82)).toBe("-22.8%");
    expect(formatRate(0)).toBe("0.0%");
  });

  it("null / NaN / 非数降级为 —", () => {
    expect(formatRate(null)).toBe(DASH);
    expect(formatRate(undefined)).toBe(DASH);
    expect(formatRate(Number.NaN)).toBe(DASH);
  });
});

describe("其他格式化", () => {
  it("分位 0~100 直接显示", () => {
    expect(formatPercentile(15)).toBe("15%");
    expect(formatPercentile(null)).toBe(DASH);
  });

  it("规模单位为亿元", () => {
    expect(formatScale(1.5)).toBe("1.50亿");
    expect(formatScale(null)).toBe(DASH);
  });
});

describe("groupItems", () => {
  it("数据不足不算异常，进折叠区", () => {
    const data: FundCheckupData = {
      as_of: "2026-12-17",
      items: [
        item({
          symbol: "1",
          is_abnormal: true,
          abnormal_labels: ["近三年最大回撤较大"]
        }),
        item({
          symbol: "2",
          data_status: "missing",
          labels: ["风险指标数据不足"]
        }),
        item({ symbol: "3", data_status: "ok" })
      ],
      coverage: { requested: 3, with_metrics: 2, missing: 1, abnormal: 1 },
      caveats: []
    };
    const g = groupItems(data);
    expect(g.abnormal.map(i => i.symbol)).toEqual(["1"]);
    expect(g.missing.map(i => i.symbol)).toEqual(["2"]);
    expect(g.normal.map(i => i.symbol)).toEqual(["3"]);
  });
});

describe("派生", () => {
  it("paginate 从 1 起切片", () => {
    const rows = [1, 2, 3, 4, 5];
    expect(paginate(rows, 1, 2)).toEqual([1, 2]);
    expect(paginate(rows, 3, 2)).toEqual([5]);
  });

  it("filterByLabels 空选中不过滤，非空任一命中", () => {
    const rows = [
      item({ symbol: "1", abnormal_labels: ["同类表现靠后"] }),
      item({ symbol: "2", abnormal_labels: ["近三年最大回撤较大"] })
    ];
    expect(filterByLabels(rows, []).map(i => i.symbol)).toEqual(["1", "2"]);
    expect(filterByLabels(rows, ["同类表现靠后"]).map(i => i.symbol)).toEqual([
      "1"
    ]);
  });
});
