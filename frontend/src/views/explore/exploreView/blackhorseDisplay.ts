/**
 * 黑马候选池的**纯展示口径**（#3718）。不依赖 Vue / router / Supabase，
 * 可单独跑单测；composable 与面板都从这里取同一份格式与语义色。
 */

import { managerSymbol, productRoute } from "@/utils/productIdentity";

/** 小数 → 带符号百分比；null / 非有限值一律「—」，不拿 0 冒充业绩。 */
export function formatAnnualized(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${value > 0 ? "+" : ""}${(value * 100).toFixed(1)}%`;
}

/** 年化数字的颜色语义：正收益用涨色，负收益用跌色，缺失用中性色。 */
export function annualizedClass(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value) || value === 0) {
    return "bh-cell--neutral";
  }
  return value > 0 ? "bh-cell--up" : "bh-cell--down";
}

export function formatScale(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${value.toFixed(2)} 亿`;
}

export function formatDays(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value) || value <= 0)
    return "—";
  return `${Math.round(value)} 天`;
}

/** 基金代码归一：源端可能是 005682.OF，展示与跳转都用 6 位裸码。 */
export function bareFundCode(code: string | null | undefined): string {
  const match = (code ?? "").match(/\d{6}/);
  return match?.[0] ?? "";
}

/** 基金详情页路由：裸 6 位码走 productIdentity 的唯一映射（不手拼路径）。 */
export function fundRoute(code: string | null | undefined): string {
  const bare = bareFundCode(code);
  return bare ? productRoute({ assetType: "fund", symbol: bare }) : "";
}

/** 经理详情页路由：mgr_code 是库内裸码，详情页 URL 用 MGR_ 命名空间（#1286）。 */
export function managerRoute(code: string | null | undefined): string {
  const bare = (code ?? "").trim();
  return bare
    ? productRoute({ assetType: "manager", symbol: managerSymbol(bare) })
    : "";
}

/** 达标任期占比：缺失为「—」，不把旧快照的无数据当 0%。 */
export function formatPassedRatio(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${(value * 100).toFixed(0)}% 达标`;
}

/** 健康度关注标签只作为事实提醒，数据缺失时明确写「暂无健康度数据」。 */
export function formatHealthFlags(flags: string[] | null | undefined): string {
  if (!Array.isArray(flags) || flags.length === 0) return "暂无健康度数据";
  return flags.join(" · ");
}

/**
 * 华泰经理同类百分位摘要（本地持久化快照，已存百分数口径 0~100）。
 * 无百分位给「—」，不拿 0 冒充；只在库内有该经理评分快照时才有值。
 * 单元格只展示百分位数字本身（列头已写「同类百分位」，不再加「综合」前缀）。
 */
export function formatScorePercentile(
  score: { overall_percent?: number | null } | null | undefined
): string {
  const v = score?.overall_percent;
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  return `${v.toFixed(1)}%`;
}
