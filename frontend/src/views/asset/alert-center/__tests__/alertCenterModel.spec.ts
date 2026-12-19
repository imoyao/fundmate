/**
 * 提醒中心纯函数回归（源 CNB #1684）。
 *
 * 重点守四类：方向文案、现价缺失不兜底、已触及/已越过、来源摘要顺序。
 * 「距现价多远」是用户点名要的体验细节，算错方向比不显示更糟。
 */
import { describe, expect, it } from "vitest";
import {
  canAddAlert,
  filterAlertRows,
  isConfiguredRow,
  quotaText,
  distanceOf,
  drawdownDistance,
  hasAnyRule,
  pctDistance,
  priceDistance,
  ruleChipText,
  sourceLabel,
  summarizeRules,
  thresholdText,
  type AlertEffectiveSummary
} from "../alertCenterModel";
import type { WatchlistAlertRule } from "@/api/watchlistAlerts";

const quote = (
  latest: number | null,
  prev: number | null = null,
  windowHigh: number | null = null
) => ({
  latest,
  prev,
  window_high: windowHigh,
  as_of: "2026-11-07"
});

describe("thresholdText", () => {
  it("到价按品种精度格式化（股票 2 位）", () => {
    expect(thresholdText("PRICE_UP", 1500, "stock")).toBe("1500.00 元");
  });

  it("基金 4 位，反映净值精度契约", () => {
    expect(thresholdText("PRICE_DOWN", 1.5, "fund")).toBe("1.5000 元");
  });

  it("幅度类带 %，缺失值给占位", () => {
    expect(thresholdText("CHANGE_PCT", 5)).toBe("5%");
    expect(thresholdText("DRAWDOWN", null)).toBe("—");
  });
});

describe("priceDistance 到价线", () => {
  it("涨到线还没到：写「还需涨」并给出百分比与金额", () => {
    const d = priceDistance("PRICE_UP", 110, 100, "stock");
    expect(d?.reached).toBe(false);
    expect(d?.text).toContain("还需涨 10.00%");
    expect(d?.text).toContain("距你设的 110.00 元");
    expect(d?.text).toContain("约 10.00 元");
  });

  it("跌到线还没到：写「还需跌」", () => {
    const d = priceDistance("PRICE_DOWN", 90, 100, "stock");
    expect(d?.text).toContain("还需跌 10.00%");
  });

  it("已越过：写「已越过」并标明是一次性", () => {
    const d = priceDistance("PRICE_UP", 100, 110, "stock");
    expect(d?.reached).toBe(true);
    expect(d?.text).toContain("已越过");
    expect(d?.text).toContain("一次性");
  });

  it("阈值与现价相等：写「已触及」而不是「还需涨 0%」", () => {
    const d = priceDistance("PRICE_UP", 100, 100, "stock");
    expect(d?.reached).toBe(true);
    expect(d?.text).toContain("已触及");
  });

  it("没有现价 / 现价为 0：返回 null（不拿 0 兜底造出 Infinity%）", () => {
    expect(priceDistance("PRICE_UP", 100, null)).toBeNull();
    expect(priceDistance("PRICE_UP", 100, 0)).toBeNull();
    expect(priceDistance("PRICE_UP", null, 100)).toBeNull();
  });
});

describe("pctDistance 单日跌幅线", () => {
  it("今日跌得比阈值多：已越过", () => {
    const d = pctDistance(5, quote(94, 100));
    expect(d?.reached).toBe(true);
    expect(d?.text).toContain("已越过");
  });

  it("今日上涨：说清「今日涨 X%，距 -N% 还差 M 个百分点」", () => {
    const d = pctDistance(5, quote(102, 100));
    expect(d?.reached).toBe(false);
    expect(d?.text).toContain("今日涨 2.00%");
    expect(d?.text).toContain("还差 7.00 个百分点");
  });

  it("缺前收：null（算不出当日涨跌幅）", () => {
    expect(pctDistance(5, quote(100, null))).toBeNull();
    expect(pctDistance(5, null)).toBeNull();
  });
});

describe("drawdownDistance 回撤线", () => {
  it("已越过阈值：写明「同一周只提醒一次」", () => {
    const d = drawdownDistance(10, quote(85, null, 100));
    expect(d?.reached).toBe(true);
    expect(d?.text).toContain("已越过");
    expect(d?.text).toContain("同一周只提醒一次");
  });

  it("未到阈值：给出还差多少个百分点", () => {
    const d = drawdownDistance(10, quote(95, null, 100));
    expect(d?.reached).toBe(false);
    expect(d?.text).toContain("还差 5.00 个百分点");
  });

  it("缺窗口高点：null", () => {
    expect(drawdownDistance(10, quote(95, null, null))).toBeNull();
  });
});

describe("distanceOf 统一入口", () => {
  it("按类型分派到对应判据", () => {
    expect(distanceOf("PRICE_UP", 110, quote(100), "stock")?.text).toContain(
      "还需涨"
    );
    expect(distanceOf("CHANGE_PCT", 5, quote(94, 100))?.reached).toBe(true);
    expect(distanceOf("DRAWDOWN", 10, quote(85, null, 100))?.reached).toBe(
      true
    );
  });
});

const effOff: AlertEffectiveSummary = {
  CHANGE_PCT: {
    is_enabled: false,
    threshold_value: 5,
    window_days: null,
    source: "off"
  },
  DRAWDOWN: {
    is_enabled: false,
    threshold_value: 10,
    window_days: 60,
    source: "off"
  }
};

function rule(
  alert_type: WatchlistAlertRule["alert_type"],
  threshold_value: number,
  is_active = true
): WatchlistAlertRule {
  return {
    id: 1,
    item_id: 1,
    alert_type,
    threshold_value,
    is_active,
    last_triggered_at: null
  };
}

describe("summarizeRules", () => {
  it("顺序固定：涨到 → 跌到 → 单日跌幅 → 回撤", () => {
    const eff: AlertEffectiveSummary = {
      CHANGE_PCT: {
        is_enabled: true,
        threshold_value: 5,
        window_days: null,
        source: "family"
      },
      DRAWDOWN: {
        is_enabled: true,
        threshold_value: 10,
        window_days: 60,
        source: "item"
      }
    };
    const out = summarizeRules(
      [rule("PRICE_DOWN", 90), rule("PRICE_UP", 110)],
      eff
    );
    expect(out.map(r => r.alertType)).toEqual([
      "PRICE_UP",
      "PRICE_DOWN",
      "CHANGE_PCT",
      "DRAWDOWN"
    ]);
  });

  it("停用的到价规则不进摘要；未启用类型不进摘要", () => {
    expect(summarizeRules([rule("PRICE_UP", 110, false)], effOff)).toEqual([]);
  });

  it("来源区分：自设 vs 沿用默认", () => {
    const eff: AlertEffectiveSummary = {
      CHANGE_PCT: {
        is_enabled: true,
        threshold_value: 5,
        window_days: null,
        source: "family"
      },
      DRAWDOWN: {
        is_enabled: true,
        threshold_value: 12,
        window_days: 60,
        source: "item"
      }
    };
    const out = summarizeRules([], eff);
    expect(out[0].source).toBe("family");
    expect(out[1].source).toBe("item");
  });
});

describe("hasAnyRule", () => {
  it("无任何规则 / 默认全关 ⇒ false", () => {
    expect(hasAnyRule([], effOff)).toBe(false);
  });

  it("有一条启用 ⇒ true", () => {
    expect(hasAnyRule([rule("PRICE_UP", 110)], effOff)).toBe(true);
  });
});

describe("ruleChipText / sourceLabel", () => {
  it("沿用默认的 chip 带标注", () => {
    const text = ruleChipText(
      { alertType: "CHANGE_PCT", threshold: 5, source: "family" },
      "stock"
    );
    expect(text).toBe("单日跌幅 5%（沿用默认）");
  });

  it("回撤 chip 带窗口", () => {
    const text = ruleChipText(
      {
        alertType: "DRAWDOWN",
        threshold: 10,
        source: "item",
        windowDays: 120
      },
      "stock"
    );
    expect(text).toBe("自高点回撤 10%（近 120 日）");
  });

  it("来源标签三态", () => {
    expect(sourceLabel("item")).toBe("自设");
    expect(sourceLabel("family")).toBe("沿用默认");
    expect(sourceLabel("off")).toBe("未启用");
  });
});

describe("默认只看已设提醒（源 CNB #1684 二轮）", () => {
  const configured = {
    rules: [rule("PRICE_UP", 110)],
    effective: effOff
  };
  const empty = { rules: [], effective: effOff };

  it("isConfiguredRow：有生效规则才算已设提醒（含沿用家庭默认的幅度类）", () => {
    expect(isConfiguredRow(configured)).toBe(true);
    expect(isConfiguredRow(empty)).toBe(false);
  });

  it("filterAlertRows：configured 只留已设提醒，all 全留", () => {
    const rows = [configured, empty];
    expect(filterAlertRows(rows, "configured")).toHaveLength(1);
    expect(filterAlertRows(rows, "all")).toHaveLength(2);
  });
});

describe("提醒条数配额（免费 10 条 / 付费不限）", () => {
  it("免费家庭：文案写明已用/上限并提示开通后不限", () => {
    const text = quotaText({
      used: 3,
      limit: 10,
      remaining: 7,
      is_paid: false
    });
    expect(text).toContain("3 / 10");
    expect(text).toContain("开通后不限");
  });

  it("付费家庭（limit=null）：文案写「不限条数」，且恒可新增", () => {
    const paid = { used: 99, limit: null, remaining: null, is_paid: true };
    expect(quotaText(paid)).toContain("不限条数");
    expect(canAddAlert(paid)).toBe(true);
  });

  it("canAddAlert：到上限即不可再加；缺配额（null）时不拦", () => {
    expect(
      canAddAlert({ used: 9, limit: 10, remaining: 1, is_paid: false })
    ).toBe(true);
    expect(
      canAddAlert({ used: 10, limit: 10, remaining: 0, is_paid: false })
    ).toBe(false);
    expect(canAddAlert(null)).toBe(true);
  });
});
