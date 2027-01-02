import { describe, expect, it } from "vitest";
import type {
  FundPerformanceResult,
  FundProfileResult,
  IndexReturnsResult,
  StockProfileResult
} from "@/api/products";
import {
  OVERVIEW_ASSET_TYPES,
  buildFundDiagnosis,
  buildFundFacts,
  buildFundMeta,
  buildFundMetrics,
  buildIndexMetrics,
  buildMarketFacts,
  buildStockMetrics,
  scaleAsOfText
} from "../productOverviewModel";

/**
 * 详情页首屏概览卡展示模型（2027-01 首屏重构）——纯函数判据。
 *
 * 钉的是三条硬口径（设计稿 `_bk/fund-detail-v2-preview.html` 用户三轮过稿）：
 * 1. **缺失不补位**：事实缺字段就不产出该格；阶段收益缺档不出列；
 *    只有「日涨跌缺基准」保留一格「—」；
 * 2. **费率不进概览**：申赎费率是分档表，只属于「费率与费用」卡；
 * 3. **基金不摆市场 / 场所**：场外人民币基金这两项是常识，其余品类照旧。
 */

const fund = (over: Partial<FundProfileResult> = {}): FundProfileResult =>
  ({
    fund_code: "023887",
    name: "永赢北证50成份指数发起C",
    fund_type: "指数型-股票",
    unit_nav: 0.8234,
    nav_date: "2026-10-09",
    change_pct: 0.402,
    company: "永赢基金管理有限公司",
    benchmark: "中证北证50成份指数收益率*95%",
    scale: 12.34,
    scale_as_of: "2026-06-30",
    create_time: "2022-03-15",
    equity_position: 76.43,
    equity_position_period: "2026Q2",
    morningstar_rating: 4,
    morningstar_rating_delta: 1,
    managers: [
      { mgr_code: "MGR0001", name: "测试经理", is_classic: true },
      { mgr_code: "MGR0002", name: "协同经理", is_classic: false }
    ],
    ...over
  }) as FundProfileResult;

const perf = (
  over: Partial<FundPerformanceResult> = {}
): FundPerformanceResult =>
  ({
    fund_kind: "fund",
    applicable: true,
    basis: "acc_nav",
    intervals: [],
    max_drawdown: -18.5,
    max_drawdown_basis: "fixed_3y",
    max_drawdown_window: "近3年",
    max_drawdown_as_of: "2026-10-09",
    volatility_1y: 20,
    as_of: "2026-10-09",
    source: "天天基金",
    ...over
  }) as FundPerformanceResult;

const stock = (over: Partial<StockProfileResult> = {}): StockProfileResult =>
  ({
    symbol: "600029",
    name: "南方航空",
    window_days: 60,
    quote_date: "2026-12-18",
    close: 5.13,
    high: 5.3,
    low: 4.6,
    change_pct: 4.06,
    day_change_pct: 1.79,
    change_amount: 0.09,
    ...over
  }) as StockProfileResult;

const index = (over: Partial<IndexReturnsResult> = {}): IndexReturnsResult =>
  ({
    index_code: "000906",
    as_of: "2026-12-18",
    close: 4231.56,
    day_change_pct: -0.83,
    ...over
  }) as IndexReturnsResult;

const PEER = {
  annual_return: 82,
  max_drawdown: 68,
  sharpe: 75,
  sortino: 65,
  win_rate: 71,
  annual_volatility: 64,
  return_drawdown_ratio: 60
};

describe("scaleAsOfText：规模退档报告期", () => {
  it("ISO 日期 → YYYYQn", () => {
    expect(scaleAsOfText("2026-06-30")).toBe("2026Q2");
    expect(scaleAsOfText("2026-09-30")).toBe("2026Q3");
  });

  it("缺失 / 不可解析 → 空串（不补占位）", () => {
    expect(scaleAsOfText(null)).toBe("");
    expect(scaleAsOfText(undefined)).toBe("");
    expect(scaleAsOfText("not-a-date")).toBe("");
  });
});

describe("buildFundMetrics：净值 + 日涨跌 + 阶段收益", () => {
  it("普通基金：净值 hero + 日涨跌 + 按固定顺序取阶段收益（不依赖接口数组顺序）", () => {
    const metrics = buildFundMetrics(
      fund(),
      perf({
        intervals: [
          { key: "1y", label: "近1年", value: 12.34 },
          { key: "1m", label: "近1月", value: 3.45 },
          { key: "3m", label: "近3月", value: null },
          { key: "ytd", label: "今年以来", value: 8.12 }
        ]
      })
    );
    expect(metrics.map(m => m.key)).toEqual([
      "unit_nav",
      "day_change",
      "1m",
      "ytd",
      "1y"
    ]);
    const nav = metrics[0];
    expect(nav).toMatchObject({
      label: "单位净值",
      value: "0.8234",
      hero: true,
      note: "净值日期 2026-10-09"
    });
    const day = metrics[1];
    expect(day).toMatchObject({ label: "日涨跌", num: 0.402 });
    expect(day.note).toBeUndefined();
    expect(metrics[2]).toMatchObject({ label: "近1月", num: 3.45 });
  });

  it("change_pct 缺失（前一日净值缺）→ 日涨跌保留「—」占位，不涂成 0 或漏列", () => {
    const metrics = buildFundMetrics(fund({ change_pct: null }), null);
    expect(metrics.map(m => m.key)).toEqual(["unit_nav", "day_change"]);
    expect(metrics[1]).toMatchObject({ value: "—", muted: true });
    expect(metrics[1].num).toBeUndefined();
  });

  it("unit_nav 缺失 → 不产出净值与日涨跌，但阶段收益照常出列", () => {
    const metrics = buildFundMetrics(
      fund({ unit_nav: null }),
      perf({ intervals: [{ key: "1m", label: "近1月", value: 3.45 }] })
    );
    expect(metrics.map(m => m.key)).toEqual(["1m"]);
  });

  it("业绩 applicable=false → 不出阶段收益（只剩净值）", () => {
    const metrics = buildFundMetrics(
      fund(),
      perf({
        applicable: false,
        intervals: [{ key: "1m", label: "近1月", value: 3.45 }]
      })
    );
    expect(metrics.map(m => m.key)).toEqual(["unit_nav", "day_change"]);
  });

  it("货基：主数字换七日年化 + 万份收益，不把「单位净值 1.0000」摆前面", () => {
    const metrics = buildFundMetrics(fund(), perf({ fund_kind: "money" }));
    expect(metrics).toEqual([]); // 货基未给年化/万份 → 不产出（不拿净值冒充）

    const money = buildFundMetrics(
      fund({ nav_date: null }),
      perf({
        fund_kind: "money",
        annual_return_7d: 1.5234,
        nav_per_10k: 0.4123
      })
    );
    expect(money.map(m => m.key)).toEqual(["annual_return_7d", "nav_per_10k"]);
    expect(money[0]).toMatchObject({
      label: "七日年化",
      value: "1.52%",
      hero: true,
      note: "净值日期 2026-10-09" // profile.nav_date 缺失时回退 perf.as_of
    });
    expect(money[1]).toMatchObject({ label: "万份收益", value: "0.4123" });
  });

  it("不产出任何费率字段（费率是分档表，只属于费率卡）", () => {
    const metrics = buildFundMetrics(fund(), perf());
    const text = JSON.stringify(metrics);
    expect(text).not.toMatch(/费率|申购|赎回/);
  });
});

describe("buildFundFacts：档案事实（六项，缺项不产出）", () => {
  it("完整档案 → 六项按固定顺序，规模带报告期、经理是可点链接", () => {
    const facts = buildFundFacts(fund());
    expect(facts.map(f => f.key)).toEqual([
      "fund_type",
      "managers",
      "scale",
      "create_time",
      "morningstar_rating",
      "equity_position"
    ]);
    const byKey = Object.fromEntries(facts.map(f => [f.key, f]));
    expect(byKey.scale).toMatchObject({ value: "12.34 亿", note: "2026Q2" });
    expect(byKey.managers.links?.map(l => l.name)).toEqual([
      "测试经理",
      "协同经理"
    ]);
    expect(byKey.managers.links?.[0].to).toMatch(/^\/manager\/MGR_/);
    expect(byKey.morningstar_rating).toMatchObject({
      value: "4 星（3年期）",
      note: "较上期 升1星"
    });
    expect(byKey.equity_position.value).toBe("76.43%（2026Q2）");
  });

  it("缺字段不补「—」：全空档案 → 零格；只给类型 → 一格", () => {
    expect(
      buildFundFacts(
        fund({
          fund_type: null,
          managers: null,
          scale: null,
          create_time: null,
          morningstar_rating: null,
          equity_position: null
        })
      )
    ).toEqual([]);
    expect(
      buildFundFacts(
        fund({
          fund_type: "混合型",
          managers: null,
          scale: null,
          create_time: null,
          morningstar_rating: null,
          equity_position: null
        })
      ).map(f => f.key)
    ).toEqual(["fund_type"]);
    expect(buildFundFacts(null)).toEqual([]);
  });

  it("规模无报告期时 note 为空（不编造季度）", () => {
    const [scale] = buildFundFacts(
      fund({
        fund_type: null,
        managers: null,
        create_time: null,
        morningstar_rating: null,
        equity_position: null,
        scale_as_of: null
      })
    );
    expect(scale.value).toBe("12.34 亿");
    expect(scale.note).toBe("");
  });
});

describe("buildFundMeta：附注行（基金公司 / 业绩基准）", () => {
  it("有值才产出，基准带 title 供截断时悬停读全文", () => {
    const meta = buildFundMeta(fund());
    expect(meta.map(m => m.key)).toEqual(["company", "benchmark"]);
    expect(meta[1].title).toBe("中证北证50成份指数收益率*95%");
  });

  it("缺失 → 空数组", () => {
    expect(buildFundMeta(fund({ company: null, benchmark: null }))).toEqual([]);
    expect(buildFundMeta(null)).toEqual([]);
  });
});

describe("buildFundDiagnosis：首屏诊断条（至少 3 个维度有分位）", () => {
  it("维度齐 → 给出一句话结论", () => {
    const d = buildFundDiagnosis(perf({ peer_percentiles: PEER }));
    expect(d).not.toBeNull();
    expect(typeof d?.conclusion).toBe("string");
    expect(d!.conclusion.length).toBeGreaterThan(0);
  });

  it("有分位的维度不足 3 个 → null（不摆空入口）", () => {
    expect(
      buildFundDiagnosis(
        perf({
          peer_percentiles: {
            annual_return: 82,
            max_drawdown: 68
          } as FundPerformanceResult["peer_percentiles"]
        })
      )
    ).toBeNull();
    expect(buildFundDiagnosis(perf())).toBeNull();
  });

  it("非基金 / 不可用 / 空 → null", () => {
    expect(
      buildFundDiagnosis(perf({ fund_kind: "money", peer_percentiles: PEER }))
    ).toBeNull();
    expect(
      buildFundDiagnosis(perf({ applicable: false, peer_percentiles: PEER }))
    ).toBeNull();
    expect(buildFundDiagnosis(null)).toBeNull();
  });
});

describe("buildStockMetrics：收盘 + 日涨跌 + 区间口径", () => {
  it("股票：5 列按序，区间窗口标签带天数", () => {
    const metrics = buildStockMetrics(stock(), "stock");
    expect(metrics.map(m => m.key)).toEqual([
      "close",
      "day_change",
      "window_change",
      "window_high",
      "window_low"
    ]);
    expect(metrics[0]).toMatchObject({
      label: "最新收盘",
      value: "5.13",
      hero: true,
      note: "行情日期 2026-12-18"
    });
    expect(metrics[1]).toMatchObject({
      label: "日涨跌",
      num: 1.79,
      note: "+0.09"
    });
    expect(metrics[2]).toMatchObject({ label: "60 交易日区间", num: 4.06 });
    expect(metrics[3]).toMatchObject({ label: "区间最高", value: "5.30" });
    expect(metrics[4]).toMatchObject({ label: "区间最低", value: "4.60" });
  });

  it("ETF 走 4 位精度；缺日涨跌保留「—」；缺区间字段不出列", () => {
    const etf = buildStockMetrics(
      stock({
        day_change_pct: null,
        change_pct: null,
        high: null
      }),
      "etf"
    );
    expect(etf.map(m => m.key)).toEqual(["close", "day_change", "window_low"]);
    expect(etf[0].value).toBe("5.1300");
    expect(etf[1]).toMatchObject({ value: "—", muted: true });
    expect(etf[2].value).toBe("4.6000");
  });

  it("无行情档案 / 无收盘 → 空数组", () => {
    expect(buildStockMetrics(null, "stock")).toEqual([]);
    expect(buildStockMetrics(stock({ close: null }), "stock")).toEqual([]);
  });
});

describe("buildIndexMetrics：最新点位 + 日涨跌", () => {
  it("点位 2 位 + 日涨跌数值（走 RiseFallText）", () => {
    const metrics = buildIndexMetrics(index());
    expect(metrics.map(m => m.key)).toEqual(["close", "day_change"]);
    expect(metrics[0]).toMatchObject({
      label: "最新点位",
      value: "4231.56",
      hero: true,
      note: "行情日期 2026-12-18"
    });
    expect(metrics[1]).toMatchObject({ label: "日涨跌", num: -0.83 });
  });

  it("缺点位 → 空数组", () => {
    expect(buildIndexMetrics(index({ close: null }))).toEqual([]);
    expect(buildIndexMetrics(null)).toEqual([]);
  });
});

describe("buildMarketFacts：非基金的市场 / 场所（基金不摆）", () => {
  it("基金返回空（场外人民币基金这两项是常识）", () => {
    expect(
      buildMarketFacts(
        { asset_type: "fund", market: "CN_A", venue: "OTC" },
        "A股",
        "场外"
      )
    ).toEqual([]);
  });

  it("股票 / 指数等有市场 / 场所就成格", () => {
    expect(
      buildMarketFacts(
        { asset_type: "stock", market: "CN_A", venue: "EXCHANGE" },
        "A股",
        "场内"
      )
    ).toEqual([
      { key: "market", label: "市场", value: "A股" },
      { key: "venue", label: "场所", value: "场内" }
    ]);
    expect(
      buildMarketFacts({ asset_type: "index", market: "CN_A" }, "A股", "")
    ).toEqual([{ key: "market", label: "市场", value: "A股" }]);
  });
});

describe("OVERVIEW_ASSET_TYPES：概览卡品类白名单", () => {
  it("组合 / 经理类不在其中（不展示代码，也没有首屏指标）", () => {
    expect([...OVERVIEW_ASSET_TYPES]).toEqual([
      "fund",
      "stock",
      "etf",
      "index",
      "bond"
    ]);
  });
});
