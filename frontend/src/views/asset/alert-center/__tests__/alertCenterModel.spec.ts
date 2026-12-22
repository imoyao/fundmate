/**
 * 提醒中心纯函数回归（源 CNB #1684）。
 *
 * 重点守四类：方向文案、现价缺失不兜底、已触及/已越过、来源摘要顺序。
 * 「距现价多远」是用户点名要的体验细节，算错方向比不显示更糟。
 */
import { describe, expect, it } from "vitest";
import {
  ALERT_PRESET_TEMPLATES,
  filterAlertRows,
  identityOf,
  inactiveRuleSummary,
  inheritsFamilyDefault,
  isConfiguredRow,
  isFamilyAlertType,
  marketBadgeOf,
  presetNewRuleCount,
  presetPreselectedIds,
  presetRulesValid,
  presetRuleSummary,
  presetSkippedRuleCount,
  presetTemplateOf,
  quotaBlocksAdd,
  quotaView,
  resolvePresetCategory,
  ruleBatchDeleteConfirmMessage,
  ruleDeleteConfirmMessage,
  ruleDeleteConfirmTitle,
  ruleStatusOf,
  ruleStatusText,
  ruleToggleActionText,
  selectableLimit,
  distanceOf,
  drawdownDistance,
  hasAnyRule,
  holdingReturnDistance,
  pctDistance,
  priceDistance,
  riseDistance,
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
    item_id: null,
    alert_type,
    threshold_value,
    is_active,
    last_triggered_at: null,
    symbol: "SH600519",
    market: "",
    venue: "EXCHANGE",
    asset_type: "stock"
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

  it("isConfiguredRow：只有**自己设过规则**才算已设提醒（沿用家庭默认不算）", () => {
    expect(isConfiguredRow(configured)).toBe(true);
    expect(isConfiguredRow(empty)).toBe(false);
    // 家庭默认开着时，`effective` 里会有 family 来源的生效项，但这不是「我单独设过」
    const inherited = {
      rules: [],
      effective: {
        CHANGE_PCT: {
          is_enabled: true,
          threshold_value: 5,
          window_days: null,
          source: "family" as const
        },
        DRAWDOWN: {
          is_enabled: true,
          threshold_value: 10,
          window_days: 60,
          source: "family" as const
        }
      }
    };
    expect(hasAnyRule(inherited.rules, inherited.effective)).toBe(true);
    expect(isConfiguredRow(inherited)).toBe(false);
    expect(inheritsFamilyDefault(inherited)).toBe(true);
    expect(inheritsFamilyDefault(configured)).toBe(false);
    expect(inheritsFamilyDefault(empty)).toBe(false);
  });

  it("filterAlertRows：configured 只留已设提醒，all 全留", () => {
    const rows = [configured, empty];
    expect(filterAlertRows(rows, "configured")).toHaveLength(1);
    expect(filterAlertRows(rows, "all")).toHaveLength(2);
  });
});

describe("标的身份展示（ui-ux 第 1 条：徽标 + 兜底，编码只渲一次）", () => {
  it("name 与 symbol 相同（反查未命中）⇒ 名称兜底，不把编码写两遍", () => {
    const d = identityOf({
      symbol: "SZ000008",
      name: "SZ000008",
      asset_type: "stock"
    });
    expect(d.fallback).toBe(true);
    expect(d.name).toBe("代码待补名称");
    expect(d.code).toBe("SZ000008");
    // 渲染出来的「名称」里不含编码：编码只在 code 那一处出现
    expect(d.name).not.toContain("SZ000008");
  });

  it("name 是裸码（SZ000008 的 000008）也算重复 ⇒ 同样兜底", () => {
    const d = identityOf({ symbol: "SZ000008", name: "000008" });
    expect(d.fallback).toBe(true);
  });

  it("name 缺失 ⇒ 兜底；name 正常 ⇒ 原样（fallback=false）", () => {
    expect(identityOf({ symbol: "SH600519", name: "" }).fallback).toBe(true);
    const ok = identityOf({
      symbol: "SH600519",
      name: "贵州茅台",
      asset_type: "stock"
    });
    expect(ok.fallback).toBe(false);
    expect(ok.name).toBe("贵州茅台");
    expect(ok.code).toBe("SH600519");
  });

  it("市场徽标：交易所级（沪 / 深 / 北 / 港 / 美）+ 场外 + 指数，板块级不做", () => {
    // 四轮（源 CNB #1684）：owner 拍板只做到**交易所级**。此前这里写的是
    // 「沪A / 深A / 科创 / 创业板 / 北交」——板块级必须按代码段推，会重新打开
    // 「不许靠代码形态猜市场」的口子（见 backend/app/core/venues.py）。
    expect(marketBadgeOf({ symbol: "SH600519", asset_type: "stock" })).toBe(
      "沪"
    );
    expect(marketBadgeOf({ symbol: "SZ000001", asset_type: "stock" })).toBe(
      "深"
    );
    expect(marketBadgeOf({ symbol: "BJ830799", asset_type: "stock" })).toBe(
      "北"
    );
    expect(marketBadgeOf({ symbol: "HK00700", asset_type: "stock" })).toBe(
      "港"
    );
    expect(marketBadgeOf({ symbol: "US:AAPL", asset_type: "stock" })).toBe(
      "美"
    );
    expect(
      marketBadgeOf({ symbol: "001414", asset_type: "fund", venue: "OTC" })
    ).toBe("场外");
    expect(marketBadgeOf({ symbol: "000300", asset_type: "index" })).toBe(
      "指数"
    );
    // 裸码 A 股给不出交易所（不猜代码段）⇒ 空串
    expect(marketBadgeOf({ symbol: "SH688981", asset_type: "stock" })).toBe(
      "沪"
    );
    // 认不出来的不编一个出来（宁可没有徽标）
    expect(marketBadgeOf({ symbol: "MGR_0001", asset_type: "manager" })).toBe(
      ""
    );
  });
});

describe("提醒条数配额（免费 10 条 / 付费不限）", () => {
  it("免费家庭：文案写明已用 / 上限", () => {
    const v = quotaView({ used: 3, limit: 10, remaining: 7, is_paid: false });
    expect(v.text).toContain("3 / 10");
  });

  it("付费家庭（limit=null）：文案写「不限条数」，且恒可新增", () => {
    const paid = { used: 99, limit: null, remaining: null, is_paid: true };
    expect(quotaView(paid).text).toContain("不限条数");
    expect(quotaBlocksAdd(paid)).toBe(false);
  });

  it("满额即不可再加；缺配额（null）时不拦", () => {
    expect(
      quotaBlocksAdd({ used: 9, limit: 10, remaining: 1, is_paid: false })
    ).toBe(false);
    expect(
      quotaBlocksAdd({ used: 10, limit: 10, remaining: 0, is_paid: false })
    ).toBe(true);
    expect(quotaBlocksAdd(null)).toBe(false);
  });
});

describe("额度分层反馈（ui-ux 第 4 条：进度 + 渐进提示 + 满额可解释）", () => {
  it("充足：只有 progress 与计数器，没有 hint", () => {
    const v = quotaView({ used: 4, limit: 10, remaining: 6, is_paid: false });
    expect(v.level).toBe("ok");
    expect(v.percent).toBe(40);
    expect(v.text).toContain("4 / 10");
    expect(v.hint).toBe("");
  });

  it("接近上限（剩余 ≤2）：给「再设 N 条将达上限」", () => {
    const v = quotaView({ used: 9, limit: 10, remaining: 1, is_paid: false });
    expect(v.level).toBe("near");
    expect(v.percent).toBe(90);
    expect(v.hint).toBe("再设 1 条将达上限");
  });

  it("满额：常驻解释（不靠灰按钮说原因），且阻断新增", () => {
    const q = { used: 10, limit: 10, remaining: 0, is_paid: false };
    const v = quotaView(q);
    expect(v.level).toBe("full");
    expect(v.percent).toBe(100);
    expect(v.hint).toBe("已达免费上限，开通后不限");
    expect(quotaBlocksAdd(q)).toBe(true);
  });

  it("付费（limit=null）：不画进度条、不设上限", () => {
    const q = { used: 99, limit: null, remaining: null, is_paid: true };
    const v = quotaView(q);
    expect(v.level).toBe("unlimited");
    expect(v.percent).toBe(0);
    expect(v.text).toContain("不限条数");
    expect(quotaBlocksAdd(q)).toBe(false);
    expect(selectableLimit(q)).toBeNull();
  });

  it("配额缺失（接口未回）：不显示任何文案，也不拦", () => {
    const v = quotaView(null);
    expect(v.level).toBe("unknown");
    expect(v.text).toBe("");
    expect(quotaBlocksAdd(null)).toBe(false);
    expect(selectableLimit(null)).toBeNull();
  });

  it("selectableLimit = 剩余额度（多选封顶用）", () => {
    expect(
      selectableLimit({ used: 7, limit: 10, remaining: 3, is_paid: false })
    ).toBe(3);
    expect(
      selectableLimit({ used: 10, limit: 10, remaining: 0, is_paid: false })
    ).toBe(0);
  });
});

describe("单日涨幅与持有收益率提醒（2026-12-19）", () => {
  it("riseDistance 只报上涨方向：越线 / 还差多少", () => {
    const hit = riseDistance(5, quote(106, 100));
    expect(hit?.reached).toBe(true);
    expect(hit?.text).toContain("已越过");
    const miss = riseDistance(5, quote(102, 100));
    expect(miss?.reached).toBe(false);
    expect(miss?.text).toContain("今日涨 2.00%");
    expect(miss?.text).toContain("还差 3.00 个百分点");
    expect(riseDistance(5, quote(100, null))).toBeNull();
  });

  it("holdingReturnDistance 按持仓收益率与阈值比方向", () => {
    const holding = {
      has_holding: true,
      quantity: 100,
      cost_price: 10,
      return_pct: 10
    };
    const up = holdingReturnDistance("HOLDING_RETURN_UP", 20, holding);
    expect(up?.reached).toBe(false);
    expect(up?.text).toContain("+10.00%");
    expect(up?.text).toContain("+20.00%");
    expect(up?.text).toContain("还差 10.00 个百分点");

    const down = holdingReturnDistance("HOLDING_RETURN_DOWN", 10, {
      ...holding,
      return_pct: -15
    });
    expect(down?.reached).toBe(true);
    expect(down?.text).toContain("已越过");
    expect(down?.text).toContain("-10.00%");
  });

  it("无持仓 / 缺收益率 ⇒ null（不拿 0 兜底）", () => {
    expect(
      holdingReturnDistance("HOLDING_RETURN_UP", 20, {
        has_holding: false,
        quantity: null,
        cost_price: null,
        return_pct: null
      })
    ).toBeNull();
    expect(holdingReturnDistance("HOLDING_RETURN_DOWN", 10, null)).toBeNull();
  });

  it("distanceOf 统一入口支持单日涨幅与持有收益率", () => {
    expect(distanceOf("CHANGE_UP", 5, quote(106, 100))?.reached).toBe(true);
    expect(
      distanceOf("HOLDING_RETURN_UP", 20, quote(100, 100), "stock", {
        has_holding: true,
        quantity: 100,
        cost_price: 10,
        return_pct: 25
      })?.reached
    ).toBe(true);
  });
});

describe("规则生命周期状态（已触发 / 已停用）", () => {
  it("ruleStatusOf 三态：生效中 / 已触发（有 last_triggered_at）/ 已停用", () => {
    expect(ruleStatusOf(rule("PRICE_UP", 110, true))).toBe("active");
    expect(ruleStatusOf(rule("PRICE_UP", 110, false))).toBe("disabled");
    const triggered: WatchlistAlertRule = {
      ...rule("PRICE_UP", 110, false),
      last_triggered_at: "2026-12-19T10:30:00"
    };
    expect(ruleStatusOf(triggered)).toBe("triggered");
    expect(ruleStatusText(triggered)).toContain("已触发 · ");
    expect(ruleStatusText(triggered)).toContain("2026-12-19 10:30");
    expect(ruleStatusText(rule("PRICE_UP", 110, false))).toBe("已停用");
  });

  it("inactiveRuleSummary 把停用 / 已触发规则列出来（不随生效摘要消失）", () => {
    const out = inactiveRuleSummary([
      {
        ...rule("PRICE_UP", 110, false),
        last_triggered_at: "2026-12-19T10:30:00"
      },
      rule("HOLDING_RETURN_UP", 20, false)
    ]);
    expect(out).toHaveLength(2);
    expect(out[0].text).toContain("涨到 110.00 元");
    expect(out[0].text).toContain("已触发");
    expect(out[1].text).toContain("已停用");
  });

  it("停用规则也算已设提醒（触发后停用的行不从列表消失）", () => {
    // `isConfiguredRow` 只认自有规则行（`rules.length > 0`，不含 summarizeRules / effective），
    // 故这里只传 rules
    expect(isConfiguredRow({ rules: [rule("PRICE_UP", 110, false)] })).toBe(
      true
    );
  });

  it("规则动作文案：启停按当前状态切换；删除不再有「恢复默认」，且确认文案区分后果", () => {
    expect(isFamilyAlertType("CHANGE_UP")).toBe(true);
    expect(isFamilyAlertType("DRAWDOWN")).toBe(true);
    expect(isFamilyAlertType("PRICE_UP")).toBe(false);
    expect(isFamilyAlertType("HOLDING_RETURN_UP")).toBe(false);

    expect(ruleToggleActionText(true)).toBe("停用");
    expect(ruleToggleActionText(false)).toBe("启用");

    expect(ruleDeleteConfirmTitle("CHANGE_PCT")).toContain("单日跌幅");

    // 家庭默认开着：删掉的只是覆盖行 ⇒ 必须说清「仍会按默认阈值提醒」
    const fallback = ruleDeleteConfirmMessage("CHANGE_PCT", {
      threshold: 3,
      familyEnabled: true,
      familyThreshold: 5
    });
    expect(fallback).toContain("沿用家庭默认");
    expect(fallback).toContain("5%");

    // 家庭默认关着：这是唯一来源 ⇒ 说清「不再提醒」，否则用户以为还能收到
    const off = ruleDeleteConfirmMessage("CHANGE_PCT", {
      threshold: 3,
      familyEnabled: false
    });
    expect(off).toContain("不再提醒");
    expect(off).toContain("3%");

    // 到价 / 持有收益率没有家庭默认，删了就没了；到价带品种精度（股票 2 位）
    expect(
      ruleDeleteConfirmMessage("PRICE_DOWN", {
        threshold: 9.25,
        assetType: "stock"
      })
    ).toContain("9.25 元");

    // 整卡删除必须带条数，不然用户不知道一次删掉了几条
    expect(ruleBatchDeleteConfirmMessage(3)).toContain("3 条");
  });
});

describe("摘要新增类型与步进文案", () => {
  it("summarizeRules 顺序含单日涨幅与持有收益率，并带出步进", () => {
    const eff: AlertEffectiveSummary = {
      CHANGE_PCT: {
        is_enabled: true,
        threshold_value: 5,
        window_days: null,
        source: "family"
      },
      CHANGE_UP: {
        is_enabled: true,
        threshold_value: 5,
        window_days: null,
        source: "family"
      },
      DRAWDOWN: {
        is_enabled: false,
        threshold_value: 10,
        window_days: 60,
        source: "off"
      }
    };
    const holdingRule: WatchlistAlertRule = {
      ...rule("HOLDING_RETURN_UP", 20),
      id: 9,
      step_pct: 10,
      last_triggered_at: "2026-12-19T10:30:00"
    };
    const out = summarizeRules([holdingRule], eff);
    expect(out.map(r => r.alertType)).toEqual([
      "CHANGE_PCT",
      "CHANGE_UP",
      "HOLDING_RETURN_UP"
    ]);
    const chip = ruleChipText(out[2], "stock");
    expect(chip).toContain("持有收益率涨到 20%");
    expect(chip).toContain("每再涨 10% 再提醒");
    expect(out[2].lastTriggeredAt).toBe("2026-12-19T10:30:00");
  });
});

describe("预设模板（股票类 / 混合类 / 债券类）", () => {
  it("三类模板阈值各自不同，债券类最严（1 个点）", () => {
    expect(ALERT_PRESET_TEMPLATES.stock.rules).toEqual([
      { alertType: "CHANGE_PCT", threshold: 5 },
      { alertType: "CHANGE_UP", threshold: 5 },
      { alertType: "DRAWDOWN", threshold: 20 }
    ]);
    expect(ALERT_PRESET_TEMPLATES.bond.rules).toEqual([
      { alertType: "CHANGE_PCT", threshold: 1 },
      { alertType: "CHANGE_UP", threshold: 1 },
      { alertType: "DRAWDOWN", threshold: 5 }
    ]);
    expect(presetTemplateOf("mixed").rules.map(r => r.threshold)).toEqual([
      3, 3, 12
    ]);
  });

  it("presetRuleSummary 展示会写入的阈值", () => {
    const text = presetRuleSummary(ALERT_PRESET_TEMPLATES.stock);
    expect(text).toContain("单日跌幅 5%");
    expect(text).toContain("单日涨幅 5%");
    expect(text).toContain("自高点回撤 20%");
  });

  it("presetRulesValid：阈值必须为正数（清空输入落成 0 时拦住提交）", () => {
    expect(presetRulesValid(ALERT_PRESET_TEMPLATES.stock.rules)).toBe(true);
    expect(presetRulesValid([{ alertType: "CHANGE_PCT", threshold: 0 }])).toBe(
      false
    );
    expect(
      presetRulesValid([{ alertType: "DRAWDOWN", threshold: Number.NaN }])
    ).toBe(false);
    expect(presetRulesValid([])).toBe(false);
  });

  it("resolvePresetCategory 优先后端 preset_category，缺省按资产类型兜底", () => {
    expect(
      resolvePresetCategory({
        item: { asset_type: "fund", preset_category: "bond" }
      })
    ).toBe("bond");
    expect(resolvePresetCategory({ item: { asset_type: "bond" } })).toBe(
      "bond"
    );
    expect(resolvePresetCategory({ item: { asset_type: "etf" } })).toBe(
      "stock"
    );
    expect(resolvePresetCategory({ item: { asset_type: "fund" } })).toBe(
      "mixed"
    );
  });

  it("presetNewRuleCount 只数新增（覆盖既有规则不占额度）", () => {
    const rows = [
      {
        item: { key: "SH600519||EXCHANGE|stock" },
        rules: [rule("CHANGE_PCT", 5)]
      },
      {
        item: { key: "SZ000001||EXCHANGE|stock" },
        rules: []
      }
    ];
    const template = ALERT_PRESET_TEMPLATES.mixed;
    expect(
      presetNewRuleCount(rows, ["SH600519||EXCHANGE|stock"], template)
    ).toBe(2);
    expect(
      presetNewRuleCount(
        rows,
        ["SH600519||EXCHANGE|stock", "SZ000001||EXCHANGE|stock"],
        template
      )
    ).toBe(5);
  });

  it("presetSkippedRuleCount：已有同类规则的会被跳过（只补空缺）", () => {
    const rows = [
      {
        item: { key: "k1" },
        rules: [rule("CHANGE_PCT", 5), rule("DRAWDOWN", 10, false)]
      },
      { item: { key: "k2" }, rules: [] }
    ];
    const template = ALERT_PRESET_TEMPLATES.mixed;
    expect(presetSkippedRuleCount(rows, ["k1"], template)).toBe(2);
    expect(presetSkippedRuleCount(rows, ["k2"], template)).toBe(0);
    expect(presetSkippedRuleCount(rows, ["k1", "k2"], template)).toBe(2);
    // 新增数 + 跳过数 = 模板规则数 × 选中标的数（一个不漏、不重复）
    const keys = ["k1", "k2"];
    expect(
      presetNewRuleCount(rows, keys, template) +
        presetSkippedRuleCount(rows, keys, template)
    ).toBe(template.rules.length * keys.length);
  });

  it("presetPreselectedIds 按模板分类预选同类标的", () => {
    const rows = [
      {
        item: {
          key: "k1",
          asset_type: "stock",
          preset_category: "stock" as const
        }
      },
      {
        item: {
          key: "k2",
          asset_type: "fund",
          preset_category: "bond" as const
        }
      },
      {
        item: {
          key: "k3",
          asset_type: "bond",
          preset_category: "bond" as const
        }
      }
    ];
    expect(presetPreselectedIds(rows, "bond")).toEqual(["k2", "k3"]);
    expect(presetPreselectedIds(rows, "mixed")).toEqual([]);
  });
});
