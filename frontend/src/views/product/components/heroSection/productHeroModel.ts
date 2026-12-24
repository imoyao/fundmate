import { formatPrice } from "@/utils/pricePrecision";
import type {
  FundProfileResult,
  IndexReturnsResult,
  StockProfileResult
} from "@/api/products";

/**
 * 详情页首屏「第一数字」锚点的取数与文案口径（#1734 · 设计 §5「识别卡含最新价/净值 + 涨跌」）。
 *
 * 为什么需要：`design.md`「数字强调三档」（hero 24 / strong 18 / label 12）在详情页
 * 几乎没用上——六个品类的首屏都是「代码 / 市场 / 场所」四格小字，用户最关心的
 * 「现在多少钱、今天涨跌」被压在第二屏的 14px 里（用户反馈：「不够鲜明」）。
 *
 * 口径一律与下方区块同源（**不新造数字**）：
 * - 基金：`unit_nav` / `change_pct` / `nav_date`（`fund-profile`）；
 * - 股票 / ETF：`close` / `day_change_pct` / `change_amount` / `quote_date`（`stock-profile`）；
 * - 指数：`close` / `day_change_pct` / `as_of`（`index-returns`，与阶段性收益同一端点）。
 *
 * 取不到主数字时返回 `null` —— 锚点**整块不渲染**，不摆一个「—」的大号数字占位
 * （设计 §6 诚实降级：没有数字却给它 hero 字号，等于把空缺念得最响）。
 */

export interface HeroQuote {
  /** 主数字的标签（单位净值 / 最新收盘 / 最新点位） */
  label: string;
  /** 已格式化的主数字（位数走 pricePrecision 契约） */
  value: string;
  /** 主数字的涨跌色类：`is-rise` / `is-fall` / 空串（中性） */
  valueClass: string;
  /** 日涨跌幅（%）；null = 缺基准（不是「没涨跌」） */
  deltaPct: number | null;
  /** 日涨跌额文本（仅场内，如 `+0.09`）；无则空串 */
  deltaAmount: string;
  /** 脚注（净值日期 / 行情日期 / 口径说明），已含标签；无则空串 */
  note: string;
}

const DASH = "—";

/**
 * 主数字的涨跌色类。
 *
 * 缺基准（null）与 0 都给空串（中性色）：`0` 与「无数据」在屏上必须区分得开，
 * 不能把「不知道」涂成跌绿或涨红。
 */
export function trendClassOf(value: number | null | undefined): string {
  if (value == null || value === 0) return "";
  return value > 0 ? "is-rise" : "is-fall";
}

/** 基金：单位净值 + 日涨跌 + 净值日期 */
export function fundHeroQuote(
  p: FundProfileResult | null | undefined
): HeroQuote | null {
  if (!p || p.unit_nav == null) return null;
  return {
    label: "单位净值",
    value: formatPrice(p.unit_nav, "fund"),
    valueClass: trendClassOf(p.change_pct),
    deltaPct: p.change_pct,
    deltaAmount: "",
    note: `净值日期 ${p.nav_date || DASH}`
  };
}

/** 股票 / ETF：最新收盘 + 当日涨跌（额与幅）+ 行情日期 */
export function stockHeroQuote(
  p: StockProfileResult | null | undefined,
  assetType?: string
): HeroQuote | null {
  if (!p || p.close == null) return null;
  const priceType =
    (assetType || "").trim().toLowerCase() === "etf" ? "etf" : "stock";
  const amount = p.change_amount;
  return {
    label: "最新收盘",
    value: formatPrice(p.close, priceType),
    // 色取**日**涨跌额（与「当日涨跌」同一口径），不是 60 日窗口涨跌幅
    valueClass: trendClassOf(amount),
    deltaPct: p.day_change_pct,
    deltaAmount:
      amount == null
        ? ""
        : `${amount > 0 ? "+" : ""}${formatPrice(amount, priceType)}`,
    note: `行情日期 ${p.quote_date || DASH}`
  };
}

/** 指数：最新点位 + 当日涨跌 + 行情日期（`index-returns` 端点，与阶段性收益同源） */
export function indexHeroQuote(
  r: IndexReturnsResult | null | undefined
): HeroQuote | null {
  if (!r || r.close == null) return null;
  return {
    label: "最新点位",
    value: formatPrice(r.close, "index"),
    valueClass: trendClassOf(r.day_change_pct),
    deltaPct: r.day_change_pct,
    deltaAmount: "",
    note: `行情日期 ${r.as_of || DASH}`
  };
}

/** 识别卡里有「第一数字」锚点的品类（bond / portfolio 暂无统一定价口径） */
export const HERO_QUOTE_ASSET_TYPES = ["fund", "stock", "etf", "index"];
