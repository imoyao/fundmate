/**
 * 产品详情页首屏「概览卡」的展示模型（2027-01 首屏重构，纯函数）。
 *
 * 设计稿：`_bk/fund-detail-v2-preview.html`（用户三轮过稿）。
 * 这里只做「接口数据 → 指标带 / 事实网格 / 附注 / 诊断条」的映射，取值口径与
 * 下方明细区块**同源**（不新造数字）：
 * - 净值 / 日涨跌 / 档案事实 ← `fund-profile`；
 * - 阶段收益（近1月 / 近3月 / 今年以来 / 近1年）与诊断结论 ← `fund-performance`；
 * - 行情口径 ← `stock-profile` / `index-returns`。
 *
 * 三条硬口径：
 * 1. **缺失不补位**：事实项缺字段就不产出该格（不摆一排「—」）；阶段收益缺某档
 *    就不出该列；只有「日涨跌缺基准」保留一格「—」（与净值同列，缺了会被误读成没涨）；
 * 2. **费率不进概览**：申赎费率是分档表格，只属于「费率与费用」卡；
 * 3. **基金不展示场所 / 市场**：场外人民币基金这两项是常识，首屏让位给档案事实；
 *    股票 / ETF / 指数 / 可转债仍在事实网格保留市场与场所。
 */
import type {
  FundPerformanceResult,
  FundProfileResult,
  IndexReturnsResult,
  StockProfileResult
} from "@/api/products";
import { formatPrice } from "@/utils/pricePrecision";
import { managerSymbol, productRoute } from "@/utils/productIdentity";
import {
  fundHeroQuote,
  indexHeroQuote,
  stockHeroQuote
} from "./heroSection/productHeroModel";
import {
  fundDiagnosisConclusion,
  fundRadarDimensions
} from "./fundDiagnosisModel";
import { formatRatingDeltaText, formatRatingText } from "./fundRatingFormat";
import { formatEquityPositionText } from "./fundPositionFormat";

const DASH = "—";

/** 概览卡支持的品类（组合 / 经理类不渲染：无身份事实也不展示代码，设计 §2.6） */
export const OVERVIEW_ASSET_TYPES = [
  "fund",
  "stock",
  "etf",
  "index",
  "bond"
] as const;

/** 概览指标带一列 */
export interface OverviewMetric {
  key: string;
  label: string;
  /** 文本值（主数字 / 价格 / 缺失占位） */
  value?: string;
  /** 数值型百分比：模板走 RiseFallText，自动带正负号与涨跌色 */
  num?: number;
  /** 首列主数字（hero 24px） */
  hero?: boolean;
  /** 辅助行（净值日期 / 涨跌额） */
  note?: string;
  /** 缺失占位「—」用弱化色 */
  muted?: boolean;
}

/** 事实项里的站内链接（经理 → 经理详情） */
export interface OverviewFactLink {
  name: string;
  to: string;
}

/** 事实网格一格（label 在上、值在下，无底色块） */
export interface OverviewFact {
  key: string;
  label: string;
  value?: string;
  note?: string;
  links?: OverviewFactLink[];
  /** 悬停补全（截断时仍可读全文） */
  title?: string;
}

/** 附注行一项（基金公司 / 业绩基准） */
export interface OverviewMeta {
  key: string;
  label: string;
  value: string;
  title?: string;
}

/** 首屏诊断条（样本不足 3 个维度时返回 null，不摆空入口） */
export interface OverviewDiagnosis {
  conclusion: string;
}

/** 阶段收益列（按展示顺序；接口按 key 给出，不依赖其数组顺序） */
const STAGE_KEYS = ["1m", "3m", "ytd", "1y"] as const;

function pctText(value: number): string {
  return `${value.toFixed(2)}%`;
}

/** 规模退档到季报期末净资产时的报告期（YYYY-MM 或 YYYYQn → YYYYQn） */
export function scaleAsOfText(raw: string | null | undefined): string {
  if (!raw) return "";
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return "";
  return `${date.getFullYear()}Q${Math.floor(date.getMonth() / 3) + 1}`;
}

function stageMetrics(perf: FundPerformanceResult | null): OverviewMetric[] {
  if (!perf?.applicable || !perf.intervals?.length) return [];
  const out: OverviewMetric[] = [];
  for (const key of STAGE_KEYS) {
    const interval = perf.intervals.find(item => item.key === key);
    if (interval && interval.value != null) {
      out.push({
        key: interval.key,
        label: interval.label,
        num: interval.value
      });
    }
  }
  return out;
}

/** 基金指标带：净值（或货基七日年化 / 万份收益）+ 日涨跌 + 阶段收益 */
export function buildFundMetrics(
  profile: FundProfileResult | null,
  perf: FundPerformanceResult | null
): OverviewMetric[] {
  const metrics: OverviewMetric[] = [];
  if (perf?.fund_kind === "money") {
    // 货基没有净值涨跌口径：主数字换七日年化 + 万份收益，不把「单位净值 1.0000」摆前面
    if (perf.applicable) {
      if (perf.annual_return_7d != null) {
        metrics.push({
          key: "annual_return_7d",
          label: "七日年化",
          value: pctText(perf.annual_return_7d),
          hero: true,
          note: `净值日期 ${profile?.nav_date || perf.as_of || DASH}`
        });
      }
      if (perf.nav_per_10k != null) {
        metrics.push({
          key: "nav_per_10k",
          label: "万份收益",
          value: formatPrice(perf.nav_per_10k, "money_fund")
        });
      }
    }
  } else {
    const quote = fundHeroQuote(profile);
    if (quote) {
      metrics.push({
        key: "unit_nav",
        label: quote.label,
        value: quote.value,
        hero: true,
        note: quote.note
      });
      if (quote.deltaPct != null) {
        metrics.push({
          key: "day_change",
          label: "日涨跌",
          num: quote.deltaPct,
          note: quote.deltaAmount || undefined
        });
      } else {
        metrics.push({
          key: "day_change",
          label: "日涨跌",
          value: DASH,
          muted: true
        });
      }
    }
  }
  metrics.push(...stageMetrics(perf));
  return metrics;
}

/** 基金事实网格：六项档案事实（费率不在这里成格） */
export function buildFundFacts(
  profile: FundProfileResult | null
): OverviewFact[] {
  if (!profile) return [];
  const facts: OverviewFact[] = [];
  if (profile.fund_type) {
    facts.push({
      key: "fund_type",
      label: "基金类型",
      value: profile.fund_type
    });
  }
  const managers = profile.managers ?? [];
  if (managers.length) {
    facts.push({
      key: "managers",
      label: "基金经理",
      links: managers.map(m => ({
        name: m.name,
        to: productRoute({
          assetType: "manager",
          symbol: managerSymbol(m.mgr_code)
        })
      })),
      title: managers.map(m => m.name).join("、")
    });
  }
  if (profile.scale != null) {
    facts.push({
      key: "scale",
      label: "最新规模",
      value: `${profile.scale.toFixed(2)} 亿`,
      note: scaleAsOfText(profile.scale_as_of),
      title: `${profile.scale.toFixed(2)} 亿${
        scaleAsOfText(profile.scale_as_of)
          ? `（${scaleAsOfText(profile.scale_as_of)}）`
          : ""
      }`
    });
  }
  if (profile.create_time) {
    facts.push({
      key: "create_time",
      label: "成立日期",
      value: profile.create_time
    });
  }
  const rating = formatRatingText(profile.morningstar_rating);
  if (rating) {
    facts.push({
      key: "morningstar_rating",
      label: "晨星评级",
      value: rating,
      note:
        formatRatingDeltaText(profile.morningstar_rating_delta) ?? undefined,
      title: `${rating}${
        formatRatingDeltaText(profile.morningstar_rating_delta)
          ? `（${formatRatingDeltaText(profile.morningstar_rating_delta)}）`
          : ""
      }`
    });
  }
  const position = formatEquityPositionText(
    profile.equity_position,
    profile.equity_position_period
  );
  if (position) {
    facts.push({
      key: "equity_position",
      label: "股票仓位",
      value: position,
      title: position
    });
  }
  return facts;
}

/** 基金附注行：基金公司 / 业绩基准 */
export function buildFundMeta(
  profile: FundProfileResult | null
): OverviewMeta[] {
  if (!profile) return [];
  const meta: OverviewMeta[] = [];
  if (profile.company) {
    meta.push({ key: "company", label: "基金公司", value: profile.company });
  }
  if (profile.benchmark) {
    meta.push({
      key: "benchmark",
      label: "业绩基准",
      value: profile.benchmark,
      title: profile.benchmark
    });
  }
  return meta;
}

/** 首屏诊断条：至少 3 个维度有同类分位才给结论（口径复用 `fundDiagnosisModel`） */
export function buildFundDiagnosis(
  perf: FundPerformanceResult | null
): OverviewDiagnosis | null {
  if (!perf || !perf.applicable || perf.fund_kind !== "fund") return null;
  const dimensions = fundRadarDimensions(perf);
  const scored = dimensions.filter(item => item.score !== null);
  if (scored.length < 3) return null;
  return { conclusion: fundDiagnosisConclusion(perf, dimensions) };
}

/** 股票 / ETF 指标带：收盘 + 日涨跌（额 & 幅）+ 区间涨跌 + 区间高低 */
export function buildStockMetrics(
  profile: StockProfileResult | null,
  assetType?: string | null
): OverviewMetric[] {
  const quote = stockHeroQuote(profile, assetType || "stock");
  if (!quote || !profile) return [];
  const priceType =
    (assetType || "").trim().toLowerCase() === "etf" ? "etf" : "stock";
  const metrics: OverviewMetric[] = [
    {
      key: "close",
      label: quote.label,
      value: quote.value,
      hero: true,
      note: quote.note
    }
  ];
  if (quote.deltaPct != null) {
    metrics.push({
      key: "day_change",
      label: "日涨跌",
      num: quote.deltaPct,
      note: quote.deltaAmount || undefined
    });
  } else {
    metrics.push({
      key: "day_change",
      label: "日涨跌",
      value: DASH,
      muted: true
    });
  }
  if (profile.change_pct != null) {
    metrics.push({
      key: "window_change",
      label: `${profile.window_days || 60} 交易日区间`,
      num: profile.change_pct
    });
  }
  if (profile.high != null) {
    metrics.push({
      key: "window_high",
      label: "区间最高",
      value: formatPrice(profile.high, priceType)
    });
  }
  if (profile.low != null) {
    metrics.push({
      key: "window_low",
      label: "区间最低",
      value: formatPrice(profile.low, priceType)
    });
  }
  return metrics;
}

/** 指数指标带：最新点位 + 日涨跌 + 行情日期 */
export function buildIndexMetrics(
  result: IndexReturnsResult | null
): OverviewMetric[] {
  const quote = indexHeroQuote(result);
  if (!quote) return [];
  const metrics: OverviewMetric[] = [
    {
      key: "close",
      label: quote.label,
      value: quote.value,
      hero: true,
      note: quote.note
    }
  ];
  if (quote.deltaPct != null) {
    metrics.push({
      key: "day_change",
      label: "日涨跌",
      num: quote.deltaPct
    });
  } else {
    metrics.push({
      key: "day_change",
      label: "日涨跌",
      value: DASH,
      muted: true
    });
  }
  return metrics;
}

/**
 * 非基金品类的事实网格：市场 / 场所（有则成格）。
 * 行业由申万行业插槽（`ProductMarketContextSection compact`）在模板里补，不在此重复。
 */
export function buildMarketFacts(
  product: {
    asset_type?: string | null;
    market?: string | null;
    venue?: string | null;
  },
  marketText: string,
  venueText: string
): OverviewFact[] {
  const type = (product.asset_type || "").trim().toLowerCase();
  if (type === "fund") return [];
  const facts: OverviewFact[] = [];
  if (product.market) {
    facts.push({ key: "market", label: "市场", value: marketText });
  }
  if (product.venue) {
    facts.push({ key: "venue", label: "场所", value: venueText });
  }
  return facts;
}
