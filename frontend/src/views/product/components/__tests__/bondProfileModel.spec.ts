/**
 * 可转债详情区块的口径回归（#1875）。
 *
 * 这里钉住四类**改回去也不会有人发现**的判据：
 * 1. 价格 3 位（可转债最小报价单位 0.001）——不是「其余 2 位」那一档；
 * 2. 「未回填 / 确无下修 / 抓取失败」三态必须分开（D68 已知限制的解法）；
 * 3. 下修历史 rows 为空时是**空数组**不是 null，且「有行」优先于 coverage；
 * 4. 「条款与强赎」卡的四类字段全空 ⇒ 整卡不渲染（不留空框）。
 */
import { describe, expect, it } from "vitest";
import type { BondAdjustBlock, BondProfileResult } from "@/api/products";
import {
  ADJUST_EMPTY_TEXT,
  BOND_DASH,
  adjustAfterClass,
  adjustCutPct,
  adjustViewState,
  bondPct,
  bondPrice,
  bondSignedPct,
  bondSize,
  hasAdjustCard,
  hasClauseCard,
  hasClauseText,
  isRedeemUrgent,
  redeemProgressText
} from "../bondProfileModel";

const profile = (over: Partial<BondProfileResult> = {}): BondProfileResult =>
  ({
    name: "测试转债",
    stock_symbol: "SH600000",
    stock_name: "测试正股",
    price: 116.036,
    convert_price: 11.11,
    convert_value: 494.69,
    premium_rate: 63.44,
    force_redeem_price: null,
    redeem_trigger_ratio: null,
    redeem_count: null,
    redeem_required: null,
    redeem_status: null,
    redeem_clause: null,
    rating: "A+",
    maturity_date: "2027-12-31",
    issue_size: 5.0,
    remain_size: 1.02,
    stock_pb: 2.15,
    ytm: -3.25,
    window_days: 60,
    basis: "前复权收盘价 / 未复权高低",
    quote: {
      quote_date: null,
      close: null,
      high: null,
      low: null,
      change_pct: null,
      prev_close: null,
      change_amount: null,
      day_change_pct: null,
      trading_days: 0,
      source: ""
    },
    adjust: { rows: [], coverage: null, checked_at: null },
    ...over
  }) as BondProfileResult;

describe("价格 / 百分比格式化：缺值 → 「—」，不编 0", () => {
  it("可转债价格 3 位（116.036 不被舍成 116.04）", () => {
    expect(bondPrice(116.036)).toBe("116.036");
    expect(bondPrice(11.11)).toBe("11.110");
  });
  it("null / undefined → 「—」（不是 0.000）", () => {
    expect(bondPrice(null)).toBe(BOND_DASH);
    expect(bondPrice(undefined)).toBe(BOND_DASH);
    expect(bondPct(null)).toBe(BOND_DASH);
    expect(bondSize(null)).toBe(BOND_DASH);
    expect(bondSignedPct(null)).toBe(BOND_DASH);
  });
  it("0 是真实值：照常格式化，不算缺值", () => {
    expect(bondPrice(0)).toBe("0.000");
    expect(bondPct(0)).toBe("0.00%");
  });
  it("百分比两位；带符号版（YTM）正数加 +、负数原样", () => {
    expect(bondPct(63.444)).toBe("63.44%");
    expect(bondSignedPct(3.25)).toBe("+3.25%");
    expect(bondSignedPct(-3.25)).toBe("-3.25%");
    expect(bondSignedPct(0)).toBe("0.00%");
  });
  it("规模带单位（亿元）", () => {
    expect(bondSize(1.02)).toBe("1.02 亿");
  });
});

describe("强赎进度与警示判据", () => {
  it("两边都有值 → 「13 / 15 天」", () => {
    expect(redeemProgressText(13, 15)).toBe("13 / 15 天");
  });
  it("缺一条腿 → 空串（不给「13 / —」半残文案）", () => {
    expect(redeemProgressText(13, null)).toBe("");
    expect(redeemProgressText(null, 15)).toBe("");
  });
  it("「公告不强赎」不上警示色（利好/中性）；其余含「强赎」的状态上警示", () => {
    expect(isRedeemUrgent("公告要强赎")).toBe(true);
    expect(isRedeemUrgent("已公告强赎")).toBe(true);
    expect(isRedeemUrgent("已满足强赎条件")).toBe(true);
    expect(isRedeemUrgent("公告不强赎")).toBe(false);
    expect(isRedeemUrgent("")).toBe(false);
    expect(isRedeemUrgent(null)).toBe(false);
  });
});

describe("「条款与强赎」卡的门控：全空 ⇒ 整卡不渲染（不留空框）", () => {
  it("强赎四类字段全空 → false", () => {
    expect(hasClauseCard(profile())).toBe(false);
    expect(hasClauseCard(null)).toBe(false);
  });
  it("任意一项有值 → true", () => {
    expect(hasClauseCard(profile({ redeem_status: "公告要强赎" }))).toBe(true);
    expect(hasClauseCard(profile({ redeem_clause: "条款原文" }))).toBe(true);
    expect(hasClauseCard(profile({ force_redeem_price: 14.44 }))).toBe(true);
    expect(hasClauseCard(profile({ redeem_count: 13 }))).toBe(true);
    expect(hasClauseCard(profile({ redeem_trigger_ratio: 130 }))).toBe(true);
    expect(hasClauseCard(profile({ redeem_required: 15 }))).toBe(true);
  });
  it("条款原文空串 / 全空白 ⇒ 不渲染原文块", () => {
    expect(hasClauseText(profile({ redeem_clause: "" }))).toBe(false);
    expect(hasClauseText(profile({ redeem_clause: "   " }))).toBe(false);
    expect(hasClauseText(profile({ redeem_clause: null }))).toBe(false);
    expect(hasClauseText(profile({ redeem_clause: "原文" }))).toBe(true);
  });
});

describe("下修历史三态空态（D68 的已知限制）", () => {
  const adjust = (over: Partial<BondAdjustBlock> = {}): BondAdjustBlock => ({
    rows: [],
    coverage: null,
    checked_at: null,
    ...over
  });
  const row = {
    shareholder_meeting_date: "2021-02-23",
    convert_price_before: 3.1,
    convert_price_after: 2.32,
    adjust_floor_price: 2.32,
    effective_date: "2021-02-24"
  };

  it("有行 → rows（即使 coverage 缺失，有数据就是有数据）", () => {
    expect(adjustViewState(adjust({ rows: [row], coverage: null }))).toBe(
      "rows"
    );
  });
  it("空 rows + coverage=null → 未回填（不能说成「无下修」）", () => {
    expect(adjustViewState(adjust())).toBe("not_backfilled");
  });
  it("空 rows + no_records / no_adjust → 确无下修", () => {
    expect(adjustViewState(adjust({ coverage: "no_records" }))).toBe(
      "no_adjust"
    );
    expect(adjustViewState(adjust({ coverage: "no_adjust" }))).toBe(
      "no_adjust"
    );
  });
  it("空 rows + failed → 抓取失败（结论不可信，与上面两态都不同）", () => {
    expect(adjustViewState(adjust({ coverage: "failed" }))).toBe("unavailable");
  });
  it("adjust 整块缺失 → 未回填（没有结论）", () => {
    expect(adjustViewState(null)).toBe("not_backfilled");
  });
  it("三态文案三句各不相同，且都非空", () => {
    const texts = Object.values(ADJUST_EMPTY_TEXT);
    expect(texts).toHaveLength(3);
    expect(new Set(texts.map(t => t.title)).size).toBe(3);
    expect(new Set(texts.map(t => t.hint)).size).toBe(3);
    for (const t of texts) {
      expect(t.title.length).toBeGreaterThan(0);
      expect(t.hint.length).toBeGreaterThan(0);
    }
  });
  it("adjust 整块缺失才整块不渲染；空 rows 也要渲染（空态文案）", () => {
    expect(hasAdjustCard(null)).toBe(false);
    expect(hasAdjustCard(adjust())).toBe(true);
  });
});

describe("下修行语义：下修后更低着「跌」色；幅度缺操作数不编 0", () => {
  const row = (before: number | null, after: number | null) => ({
    shareholder_meeting_date: "2021-02-23",
    convert_price_before: before,
    convert_price_after: after,
    adjust_floor_price: null,
    effective_date: null
  });

  it("下修后转股价更低 → is-down", () => {
    expect(adjustAfterClass(row(9.97, 8.0))).toBe("is-down");
  });
  it("没有下修（相等）或反例（更高）→ 不着色", () => {
    expect(adjustAfterClass(row(8.0, 8.0))).toBe("");
    expect(adjustAfterClass(row(8.0, 9.0))).toBe("");
  });
  it("缺操作数 → 不着色（不知道就不上色）", () => {
    expect(adjustAfterClass(row(null, 8.0))).toBe("");
    expect(adjustAfterClass(row(8.0, null))).toBe("");
  });
  it("下修幅度（%）：缺操作数 / 分母非正 → null（不编 0）", () => {
    expect(adjustCutPct(row(9.97, 8.0))).toBe(-19.76);
    expect(adjustCutPct(row(null, 8.0))).toBeNull();
    expect(adjustCutPct(row(0, 8.0))).toBeNull();
  });
});
