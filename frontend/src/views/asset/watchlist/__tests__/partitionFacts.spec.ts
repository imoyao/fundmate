import { describe, expect, it } from "vitest";
import type { WatchlistItem } from "@/api/watchlist";
import {
  kpiOf,
  partitionsOf,
  hasHolding
} from "../components/quickView/partitionFacts";

/**
 * 品类信息矩阵防假绿：KPI 必须按品类换数，空分区整块不渲染。
 * 用最小字段集构造，缺字段一律视同后端下发 null。
 */
function row(patch: Record<string, unknown>): WatchlistItem {
  return {
    id: 1,
    symbol: "000001",
    asset_type: "fund",
    ...patch
  } as unknown as WatchlistItem;
}

describe("速览抽屉品类信息矩阵", () => {
  it("有持仓的基金不占 KPI 位（收益与市值由持有区块给）", () => {
    const item = row({
      asset_type: "fund",
      holding_quantity: 12000,
      holding_pnl: 144,
      holding_pnl_percent: 12
    });
    expect(hasHolding(item)).toBe(true);
    expect(kpiOf(item)).toBeNull();
  });

  it("基金分区给类型、最大回撤与关联产品，缺失值落 —", () => {
    const item = row({
      asset_type: "fund",
      type_label: "混合型",
      fund_max_drawdown: -18.42,
      fund_max_drawdown_window: "近3年",
      fund_max_drawdown_as_of: "2026-09-18"
    });
    const sections = partitionsOf(item);
    expect(sections).toHaveLength(1);
    expect(sections[0].title).toBe("基金信息");
    expect(sections[0].facts).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ label: "类型", value: "混合型" }),
        expect.objectContaining({
          label: "最大回撤",
          value: "-18.42%",
          note: "近3年 · 截至 2026-09-18"
        }),
        expect.objectContaining({ label: "关联产品", value: "—" })
      ])
    );
  });

  it("最大回撤「截至」日期归一为 YYYY-MM-DD（#1864）", () => {
    const item = row({
      asset_type: "fund",
      fund_max_drawdown: -18.42,
      fund_max_drawdown_window: "近3年",
      fund_max_drawdown_as_of: "2026-09-18T00:00:00"
    });
    const dd = partitionsOf(item)[0].facts.find(f => f.label === "最大回撤");
    expect(dd?.note).toBe("近3年 · 截至 2026-09-18");
  });

  it("基金类型优先展示后端下发的小类，缺失才回退大类标签（#1864）", () => {
    const withSub = row({
      asset_type: "fund",
      type_label: "基金",
      fund_type: "指数型-股票"
    });
    expect(partitionsOf(withSub)[0].facts).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ label: "类型", value: "指数型-股票" })
      ])
    );
    const fallback = row({
      asset_type: "fund",
      type_label: "基金",
      fund_type: null
    });
    expect(partitionsOf(fallback)[0].facts).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ label: "类型", value: "基金" })
      ])
    );
  });

  it("未持仓可转债的 KPI 换成转股溢价率与到期税前收益", () => {
    const item = row({
      asset_type: "bond",
      bond_premium_rate: 25,
      bond_convert_value: 94.74,
      bond_ytm: 2.31,
      bond_remain_size: 8.4,
      bond_force_redeem_price: 16.25,
      bond_redeem_status: "未触发",
      bond_redeem_count: 3,
      bond_redeem_required: 15,
      bond_adjust_count: 1,
      bond_last_adjust_date: "2025-09-12",
      bond_adjust_floor_price: 9.8,
      bond_stock_name: "XX股份",
      bond_stock_pb: 1.82
    });
    const kpi = kpiOf(item);
    expect(kpi?.title).toBe("转债估值");
    expect(kpi?.items.map(i => i.value)).toEqual(["25.00%", "2.31%"]);
    expect(kpi?.items[0].sub).toBe("转股价值 94.74");
    expect(partitionsOf(item).map(p => p.title)).toEqual([
      "转债条款",
      "强赎",
      "下修与正股"
    ]);
  });

  it("指数给市盈率与股息率，关联产品列在分区里", () => {
    const item = row({
      asset_type: "index",
      index_pe: 12.4,
      index_pe_2: 12.8,
      index_dividend_yield: 2.31,
      index_valuation_date: "2026-09-18",
      link_count: 3,
      links: [{ code: "510300", name: "沪深300ETF" }]
    });
    expect(kpiOf(item)?.items.map(i => i.value)).toEqual(["12.40", "2.31%"]);
    const linked = partitionsOf(item).find(p => p.title === "关联产品");
    expect(linked?.facts[0]).toEqual(
      expect.objectContaining({
        label: "跟踪 ETF",
        value: "3 只",
        note: "沪深300ETF"
      })
    );
  });

  it("组合 KPI 用近半年收益与年化波动率，且带涨跌语义", () => {
    const item = row({
      asset_type: "portfolio",
      return_6m: 4.82,
      return_1q: 3.15,
      volatility: 8.6,
      sharpe_ratio: 1.24
    });
    const kpi = kpiOf(item);
    expect(kpi?.items[0]).toEqual(
      expect.objectContaining({
        label: "近半年收益",
        value: "+4.82%",
        tone: "rise"
      })
    );
    expect(kpi?.items[1].value).toBe("8.60%");
  });

  it("字段全空时分区整块不渲染，不留空框", () => {
    expect(partitionsOf(row({ asset_type: "fund" }))).toEqual([]);
    expect(partitionsOf(row({ asset_type: "manager" }))).toEqual([]);
  });

  it("股票行把今日估算、所属板块与主力净流入放进同一分区", () => {
    const item = row({
      asset_type: "stock",
      sector: "半导体",
      main_inflow: 123456789
    });
    const sections = partitionsOf(item, {
      todayEstimate: { value: 123.45, ratio: 1.23, status: "estimated" }
    });
    const flow = sections.find(p => p.title === "今日与资金面");
    expect(flow?.facts).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          label: "今日估算",
          value: "+¥123.45",
          note: "+1.23% · 估",
          tone: "rise"
        }),
        expect.objectContaining({ label: "所属板块", value: "半导体" }),
        expect.objectContaining({
          label: "主力净流入",
          value: "1.23亿",
          tone: "rise"
        })
      ])
    );
  });

  it("没有实时行情时今日估算不渲染空框，也不填 0", () => {
    const item = row({ asset_type: "fund", type_label: "混合型" });
    const sections = partitionsOf(item, {
      todayEstimate: { value: null, ratio: null, status: null }
    });
    expect(sections.some(p => p.title === "今日与资金面")).toBe(false);
  });
});
