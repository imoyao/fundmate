/**
 * 交易场所身份派生单测（转托管设计 §4）。
 *
 * 这里的每条断言都对应一个**真机上出过的错**（2026-12-06，`#/investment/manual`
 * → 华泰证券 → 搜 161715 → 点「场外申购」）：
 *
 * - 搜索框被清空：`el-select` 用 `value-key="symbol"` 认选中项，`symbol` 一被改写就
 *   匹配不到候选，label 落到 `value.label`（本类型没有该字段）⇒ 显示为空；
 * - 场所控件自己消失：它的显示条件是「带前缀的 symbol」，而它改写的正是这个前缀；
 * - 切不回来：派生对象被回流当成「新选中」，`original` 被覆盖成场外形。
 *
 * 修法是把两个身份分开：搜索原形（带前缀，永不改写）与交易身份（原形 + 场所派生）。
 * 故判据是——**派生只产出新对象，搜索原形一个字段都不许动**。
 */
import { describe, it, expect } from "vitest";
import {
  hasExchangePrefix,
  resolveTradeOption,
  stripExchangePrefix,
  supportsVenueToggle,
  toOtcOption
} from "../venueOption";
import { buildBuyPayload, type BuyPayloadForm } from "../buyFormPayload";

const LOF = {
  symbol: "SZ161715",
  name: "大宗商品LOF",
  market: "CN_A",
  type: "etf",
  type_label: "ETF"
} as const;

describe("场内 / 场外交易所前缀", () => {
  it("认前缀码，不认裸码", () => {
    expect(hasExchangePrefix("SZ161715")).toBe(true);
    expect(hasExchangePrefix("SH501010")).toBe(true);
    expect(hasExchangePrefix("BJ430047")).toBe(true);
    expect(hasExchangePrefix("161715")).toBe(false);
    // 场外基金代码由证监会独立分配，六位数字但无交易所归属
    expect(hasExchangePrefix("110011")).toBe(false);
  });

  it("去掉前缀只去前缀，不碰其余部分", () => {
    expect(stripExchangePrefix("SZ161715")).toBe("161715");
    expect(stripExchangePrefix("161715")).toBe("161715");
    expect(stripExchangePrefix("  SH600519 ")).toBe("600519");
  });
});

describe("supportsVenueToggle：开关只认搜索原形", () => {
  it("股票账户里的场内 LOF / ETF 才显示", () => {
    expect(supportsVenueToggle(LOF, "stock")).toBe(true);
  });

  it("基金/银行账户、非 ETF/LOF、未选标的都不显示", () => {
    expect(supportsVenueToggle(LOF, "fund")).toBe(false);
    expect(supportsVenueToggle({ ...LOF, type: "stock" }, "stock")).toBe(false);
    expect(supportsVenueToggle(null, "stock")).toBe(false);
  });

  it("场外形（裸码 + fund）不算可切换：喂回去就等于让开关对自己成立，点一下就自隐", () => {
    const otc = toOtcOption(LOF);
    expect(supportsVenueToggle(otc, "stock")).toBe(false);
  });
});

describe("resolveTradeOption：派生不动物件", () => {
  it("场内原样返回同一引用（派生不该顺手改写原对象）", () => {
    expect(resolveTradeOption(LOF, "exchange")).toBe(LOF);
  });

  it("场外派生为「裸码 + fund + OTC 标记」，且不改写入参", () => {
    const base = { ...LOF };
    const otc = resolveTradeOption(base, "otc");

    expect(otc).not.toBe(base);
    expect(otc).toMatchObject({
      symbol: "161715",
      name: "大宗商品LOF",
      type: "fund",
      market: "CN_A",
      otc: true
    });
    // 搜索原形必须一个字段都没变——el-select 的 value-key 就是它的 symbol
    expect(base).toEqual(LOF);
  });

  it("未选标的时恒为 null", () => {
    expect(resolveTradeOption(null, "otc")).toBeNull();
  });
});

describe("派生身份 → 载荷口径（两个模块必须同口径）", () => {
  const formOf = (symbol: string, type: string): BuyPayloadForm => ({
    symbol,
    name: "大宗商品LOF",
    market: "CN_A",
    type,
    ledger_id: 12,
    price: 2.561,
    buyAmount: 998.79,
    fee: 0,
    currency: "CNY",
    trade_date: "2026-01-29",
    notes: "",
    allocation: "longterm",
    isAfter15: false
  });

  it("切到「场外申购」后的身份，提交即 venue=OTC + price_basis=nav", () => {
    const otc = resolveTradeOption(LOF, "otc")!;
    const body = buildBuyPayload({
      form: formOf(otc.symbol, otc.type),
      accountName: "同花顺（银河证券）",
      quantity: 390,
      confirmDate: "2026-01-30",
      navPending: false,
      navDate: "2026-01-29",
      feeMode: "amount"
    });
    expect(body.symbol).toBe("161715");
    expect(body.type).toBe("fund");
    expect(body.venue).toBe("OTC");
    expect(body.price_basis).toBe("nav");
    expect(body.quantity).toBe(390);
    expect(body.avg_price).toBe(2.561);
  });

  it("切回「场内」后的身份，仍走撮合价口径（不带 venue / price_basis）", () => {
    const ex = resolveTradeOption(LOF, "exchange")!;
    const body = buildBuyPayload({
      form: formOf(ex.symbol, ex.type),
      accountName: "同花顺（银河证券）",
      quantity: 100,
      confirmDate: "2026-01-29",
      navPending: false,
      navDate: "2026-01-29",
      feeMode: "amount"
    });
    expect(body.symbol).toBe("SZ161715");
    expect(body.type).toBe("etf");
    expect(body.venue).toBeUndefined();
    expect(body.price_basis).toBeUndefined();
  });
});
