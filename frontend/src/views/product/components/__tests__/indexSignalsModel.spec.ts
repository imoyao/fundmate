import { describe, expect, it } from "vitest";
import type { EtfTrackingResult, IndexSignalsResult } from "@/api/products";
import {
  DASH,
  dcaView,
  feederView,
  drawdownView,
  erpView,
  pctText,
  percentileHint,
  percentileText,
  ppText,
  premiumView,
  signalsInfo,
  trackingInfo,
  trackingView,
  trendPositionView
} from "../indexSignalsModel";

const meta = {
  available: true,
  reason: null,
  source: "test",
  as_of: "2026-12-22",
  age_note: "口径说明"
};

function signals(): IndexSignalsResult {
  return {
    index_code: "000300",
    as_of: "2026-12-22",
    disclaimer: "客观参考，非投资建议",
    erp: {
      ...meta,
      erp_pct: 4.25,
      percentile: 62.5,
      sample_points: 24,
      percentile_metric: "ERP 近 5 年月频分位",
      caveats: ["ERP 口径"]
    },
    dca_backtest: {
      ...meta,
      months: 24,
      start_date: "2024-01-02",
      end_date: "2025-12-01",
      flat: { invested: 24000, final_value: 26000, return_pct: 8.33 },
      tiered: { invested: 48000, final_value: 54000, return_pct: 12.5 },
      multiplier_rule: {
        low_percentile: 30,
        high_percentile: 70,
        low: 2,
        mid: 1,
        high: 0.5,
        base_amount: 1000
      },
      caveats: ["定投口径"]
    },
    drawdown_position: {
      ...meta,
      drawdown_from_high_pct: -5.2,
      high_date: "2026-10-01",
      high_close: 4200,
      close: 3980,
      days: 243
    },
    trend_position: {
      ...meta,
      momentum: { m3: 5.5, m6: -2.1, y1: 12.8 },
      ma: [
        {
          window: 20,
          ma: 4100,
          close: 3980,
          deviation_pct: -2.93,
          available: true,
          reason: null
        },
        {
          window: 60,
          ma: 4000,
          close: 3980,
          deviation_pct: -0.5,
          available: true,
          reason: null
        },
        {
          window: 120,
          ma: null,
          close: null,
          deviation_pct: null,
          available: false,
          reason: "日线样本不足（80 < 120 个交易日）"
        }
      ],
      caveats: ["趋势口径"]
    },
    caveats: ["整体口径"]
  };
}

function tracking(): EtfTrackingResult {
  return {
    etf_code: "510300",
    index_code: "000300",
    as_of: "2026-12-22",
    disclaimer: "客观参考，非投资建议",
    tracking: {
      ...meta,
      total_deviation_pp: -0.4,
      nav_deviation_pp: -0.3,
      fee_drag_pp: -0.2,
      residual_pp: -0.1,
      premium_noise_pp: -0.1,
      days: 380,
      start_date: "2025-12-01",
      end_date: "2026-12-22",
      caveats: ["三层可加"]
    },
    feeder: {
      ...meta,
      feeder_code: "000051",
      feeder_annual_fee_pct: 1.0,
      etf_annual_fee_pct: 0.6,
      fee_gap_pp: 0.4,
      caveats: ["联接只比费率"]
    },
    premium: {
      ...meta,
      premium_pct: 0.12,
      price: 4.01,
      nav: 4.0
    },
    caveats: ["整体口径"]
  };
}

describe("百分比与分位格式化", () => {
  it("null 一律「—」，不补 0", () => {
    expect(pctText(null)).toBe(DASH);
    expect(percentileText(null)).toBe(DASH);
    expect(ppText(null)).toBe(DASH);
  });

  it("正数补 +，负数原样", () => {
    expect(pctText(1.2)).toBe("+1.20%");
    expect(pctText(-1.2)).toBe("-1.20%");
    expect(pctText(1.2, false)).toBe("1.20%");
    expect(ppText(-0.4)).toBe("-0.40pp");
  });

  it("分位档位只给中性描述", () => {
    expect(percentileHint(null)).toBe("");
    expect(percentileHint(80)).toBe("偏高");
    expect(percentileHint(50)).toBe("中性");
    expect(percentileHint(10)).toBe("偏低");
  });
});

describe("ERP 块", () => {
  it("可用时给数值 + 分位 + 中性档位", () => {
    const view = erpView(signals().erp);
    expect(view.available).toBe(true);
    expect(view.valueText).toBe("4.25%");
    expect(view.percentileText).toBe("62.5%");
    expect(view.hint).toBe("中性");
    expect(view.caveat).toBe("ERP 口径");
  });

  it("不可用时只给原因，数字全「—」", () => {
    const view = erpView({
      ...signals().erp,
      available: false,
      reason: "样本不足",
      erp_pct: null,
      percentile: null
    });
    expect(view.available).toBe(false);
    expect(view.reason).toBe("样本不足");
    expect(view.valueText).toBe(DASH);
    expect(view.percentileText).toBe(DASH);
  });
});

describe("定投回测块", () => {
  it("可用时两组都给数字", () => {
    const view = dcaView(signals().dca_backtest);
    expect(view.available).toBe(true);
    expect(view.flat.investedText).toBe("24000 元");
    expect(view.tiered.returnText).toBe("+12.50%");
    expect(view.spanText).toContain("24 期");
    expect(view.multiplierText).toContain("2 倍");
  });

  it("不可用时两组都是「—」，倍数规则仍给", () => {
    const view = dcaView({
      ...signals().dca_backtest,
      available: false,
      reason: "期数不足",
      flat: null,
      tiered: null
    });
    expect(view.available).toBe(false);
    expect(view.flat.investedText).toBe(DASH);
    expect(view.tiered.returnText).toBe(DASH);
    expect(view.multiplierText).toContain("0.5 倍");
  });
});

describe("回撤位置块", () => {
  it("可用时给距离与最高点", () => {
    const view = drawdownView(signals().drawdown_position);
    expect(view.available).toBe(true);
    expect(view.valueText).toBe("-5.20%");
    expect(view.metaText).toContain("4200");
  });

  it("不可用时给原因", () => {
    const view = drawdownView({
      ...signals().drawdown_position,
      available: false,
      reason: "无日线",
      drawdown_from_high_pct: null
    });
    expect(view.available).toBe(false);
    expect(view.reason).toBe("无日线");
    expect(view.valueText).toBe(DASH);
  });
});

describe("ETF 跟踪偏离", () => {
  it("三层全部渲染，null 层显示「—」", () => {
    const view = trackingView(tracking());
    expect(view.available).toBe(true);
    const byKey = Object.fromEntries(view.rows.map(r => [r.key, r.value]));
    expect(byKey.total).toBe("-0.40pp");
    expect(byKey.fee).toBe("-0.20pp");
    expect(byKey.residual).toBe("-0.10pp");
    expect(byKey.premium).toBe("-0.10pp");

    const degraded = trackingView({
      ...tracking(),
      tracking: {
        ...tracking().tracking,
        fee_drag_pp: null,
        residual_pp: null
      }
    });
    const keys = Object.fromEntries(degraded.rows.map(r => [r.key, r.value]));
    expect(keys.fee).toBe(DASH);
    expect(keys.residual).toBe(DASH);
  });

  it("不可用时只给原因、不摆空壳行", () => {
    const view = trackingView({
      ...tracking(),
      tracking: {
        ...tracking().tracking,
        available: false,
        reason: "无关联指数"
      }
    });
    expect(view.available).toBe(false);
    expect(view.reason).toBe("无关联指数");
    expect(view.rows).toEqual([]);
  });

  it("折溢价率可用 / 不可用两条路径", () => {
    expect(premiumView(tracking()).valueText).toBe("+0.12%");
    const degraded = premiumView({
      ...tracking(),
      premium: {
        ...tracking().premium,
        available: false,
        reason: "缺净值",
        premium_pct: null
      }
    });
    expect(degraded.available).toBe(false);
    expect(degraded.valueText).toBe(DASH);
    expect(degraded.reason).toBe("缺净值");
  });

  it("联接层损耗：可用给费率差，缺数给原因", () => {
    const view = feederView(tracking());
    expect(view.available).toBe(true);
    expect(view.gapText).toBe("+0.40pp");
    expect(view.metaText).toContain("联接 1.00%/年");
    const degraded = feederView({
      ...tracking(),
      feeder: {
        ...tracking().feeder,
        available: false,
        reason: "无联接基金记录",
        fee_gap_pp: null
      }
    });
    expect(degraded.available).toBe(false);
    expect(degraded.gapText).toBe(DASH);
  });

  it("口径说明合并 age_note / caveats / disclaimer", () => {
    expect(signalsInfo(signals())).toContain("客观参考，非投资建议");
    expect(signalsInfo(signals())).toContain("ERP 口径");
    expect(trackingInfo(tracking())).toContain("三层可加");
    expect(trackingInfo(null)).toBe("");
  });
});

describe("趋势位置块", () => {
  it("动量三点与均线三行都渲染，负偏离带负号", () => {
    const view = trendPositionView(signals().trend_position);
    expect(view.available).toBe(true);
    const byKey = Object.fromEntries(
      view.momentumRows.map(r => [r.key, r.valueText])
    );
    expect(byKey.m3).toBe("+5.50%");
    expect(byKey.m6).toBe("-2.10%");
    expect(byKey.y1).toBe("+12.80%");
    expect(view.maRows).toHaveLength(3);
    expect(view.maRows[0].label).toBe("20 日");
    expect(view.maRows[0].deviationText).toBe("-2.93%");
    expect(view.maRows[0].maText).toBe("4100.00");
  });

  it("样本不足的均线行显示「—」并给原因，不回退成更短窗口", () => {
    const view = trendPositionView(signals().trend_position);
    const row = view.maRows[2];
    expect(row.available).toBe(false);
    expect(row.maText).toBe(DASH);
    expect(row.deviationText).toBe(DASH);
    expect(row.reason).toContain("样本不足");
  });

  it("整块不可用时只给原因，不摆空壳数字", () => {
    const view = trendPositionView({
      ...signals().trend_position,
      available: false,
      reason: "暂无该指数日线序列"
    });
    expect(view.available).toBe(false);
    expect(view.reason).toBe("暂无该指数日线序列");
    expect(view.momentumRows.every(r => r.valueText === DASH)).toBe(true);
  });

  it("缺块时降级为空视图（不抛错）", () => {
    const view = trendPositionView(undefined);
    expect(view.available).toBe(false);
    expect(view.maRows).toEqual([]);
  });
});
