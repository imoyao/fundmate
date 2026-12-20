import { describe, expect, it } from "vitest";
import {
  fundHeroQuote,
  indexHeroQuote,
  stockHeroQuote,
  trendClassOf
} from "../productHeroModel";
import type {
  FundProfileResult,
  IndexReturnsResult,
  StockProfileResult
} from "@/api/products";

const fund = (over: Partial<FundProfileResult> = {}): FundProfileResult =>
  ({
    fund_code: "023887",
    unit_nav: 0.8234,
    nav_date: "2026-10-09",
    change_pct: 0.402,
    ...over
  }) as FundProfileResult;

const stock = (over: Partial<StockProfileResult> = {}): StockProfileResult =>
  ({
    close: 5.13,
    quote_date: "2026-12-18",
    day_change_pct: 1.79,
    change_amount: 0.09,
    ...over
  }) as StockProfileResult;

const idx = (over: Partial<IndexReturnsResult> = {}): IndexReturnsResult =>
  ({
    index_code: "000906",
    as_of: "2026-12-18",
    close: 5230.63,
    day_change_pct: -1.42,
    ...over
  }) as IndexReturnsResult;

describe("trendClassOf：缺基准与 0 都不上色", () => {
  it("正数涨、负数跌", () => {
    expect(trendClassOf(1.2)).toBe("is-rise");
    expect(trendClassOf(-0.3)).toBe("is-fall");
  });
  it("0 与 null 中性（「不知道」不能被涂成涨或跌）", () => {
    expect(trendClassOf(0)).toBe("");
    expect(trendClassOf(null)).toBe("");
    expect(trendClassOf(undefined)).toBe("");
  });
});

describe("fundHeroQuote：单位净值 + 日涨跌 + 净值日期", () => {
  it("净值走 pricePrecision 契约 4 位，涨跌色取 change_pct", () => {
    const q = fundHeroQuote(fund())!;
    expect(q.label).toBe("单位净值");
    expect(q.value).toBe("0.8234");
    expect(q.deltaPct).toBe(0.402);
    expect(q.valueClass).toBe("is-rise");
    expect(q.note).toBe("净值日期 2026-10-09");
  });
  it("change_pct 为 null（前一日净值缺失）→ 中性，不涂绿", () => {
    expect(fundHeroQuote(fund({ change_pct: null }))!.valueClass).toBe("");
  });
  it("unit_nav 缺失 → 整块不渲染（返回 null，不摆「—」大数字）", () => {
    expect(fundHeroQuote(fund({ unit_nav: null }))).toBeNull();
    expect(fundHeroQuote(null)).toBeNull();
  });
  it("nav_date 缺失 → 日期降级为「—」", () => {
    expect(fundHeroQuote(fund({ nav_date: null }))!.note).toBe("净值日期 —");
  });
});

describe("stockHeroQuote：最新收盘 + 当日涨跌（额 & 幅）+ 行情日期", () => {
  it("股票 2 位、ETF 4 位（走 pricePrecision）", () => {
    expect(stockHeroQuote(stock(), "stock")!.value).toBe("5.13");
    expect(stockHeroQuote(stock({ close: 1.2345 }), "etf")!.value).toBe(
      "1.2345"
    );
  });
  it("涨跌色取**日**涨跌额（不是 60 日窗口 change_pct）", () => {
    const q = stockHeroQuote(stock({ change_amount: -0.12 }), "stock")!;
    expect(q.valueClass).toBe("is-fall");
    expect(q.deltaAmount).toBe("-0.12");
    expect(q.deltaPct).toBe(1.79);
  });
  it("正数涨跌额带 + 号（方向不依赖颜色也能读出）", () => {
    expect(stockHeroQuote(stock(), "stock")!.deltaAmount).toBe("+0.09");
  });
  it("ETF 涨跌额走 4 位精度，不把 -0.004 舍成 -0.00", () => {
    const q = stockHeroQuote(stock({ change_amount: -0.004 }), "etf")!;
    expect(q.deltaAmount).toBe("-0.0040");
    expect(
      stockHeroQuote(stock({ change_amount: 0.004 }), "etf")!.deltaAmount
    ).toBe("+0.0040");
  });
  it("close 缺失 → null（整块不渲染）", () => {
    expect(stockHeroQuote(stock({ close: null }), "stock")).toBeNull();
  });
});

describe("indexHeroQuote：最新点位 + 当日涨跌 + 行情日期", () => {
  it("点位 2 位，跌色取 day_change_pct", () => {
    const q = indexHeroQuote(idx())!;
    expect(q.label).toBe("最新点位");
    expect(q.value).toBe("5230.63");
    expect(q.valueClass).toBe("is-fall");
    expect(q.deltaPct).toBe(-1.42);
    expect(q.note).toBe("行情日期 2026-12-18");
  });
  it("close 缺失（上游两路全空）→ null", () => {
    expect(indexHeroQuote(idx({ close: null }))).toBeNull();
  });
});
