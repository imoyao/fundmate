import { describe, expect, it } from "vitest";
import type { WatchlistItem } from "@/api/watchlist";
import { isOffExchangeFund, navAnchorOf } from "../navAnchor";

function row(patch: Record<string, unknown>): WatchlistItem {
  return {
    id: 1,
    symbol: "000001",
    asset_type: "fund",
    ...patch
  } as unknown as WatchlistItem;
}

describe("场外基金抽屉锚点（#1864）", () => {
  it("只有场外基金走净值锚点；场内基金与股票走价格锚点", () => {
    expect(isOffExchangeFund(row({ venue: "OTC" }))).toBe(true);
    expect(isOffExchangeFund(row({ venue: "SZ" }))).toBe(false);
    expect(isOffExchangeFund(row({ asset_type: "stock", venue: "OTC" }))).toBe(
      false
    );
  });

  it("锚点带「当前净值」标签，净值取 current_price、涨跌幅取 change_pct", () => {
    const anchor = navAnchorOf(
      row({
        venue: "OTC",
        current_price: 1.2345,
        change_pct: 0.82,
        price_as_of: "2026-12-20"
      })
    );
    expect(anchor).toEqual({
      navLabel: "当前净值",
      nav: 1.2345,
      navDate: "2026-12-20",
      changePct: 0.82
    });
  });

  it("涨跌幅缺失返回 null（视图降级为「暂无涨跌数据」，不填 0）", () => {
    const anchor = navAnchorOf(
      row({ venue: "OTC", current_price: 1.2345, change_pct: null })
    );
    expect(anchor?.changePct).toBeNull();
  });

  it("净值缺失（0 / null）整块不渲染", () => {
    expect(navAnchorOf(row({ venue: "OTC", current_price: 0 }))).toBeNull();
    expect(navAnchorOf(row({ venue: "OTC", current_price: null }))).toBeNull();
  });
});
