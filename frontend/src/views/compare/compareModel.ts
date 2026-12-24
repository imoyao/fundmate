/**
 * 对比页纯函数：格式化、优/接近标记、SVG 走势路径计算。
 * 方向/verdict 全部来自服务端权威表，这里只做呈现，不重抄方向表、不打分、不排序。
 */
import type { CompareBlock, CompareResult, CompareTableRow } from "@/api/products/compare";

export const COMPARE_RANGES = [
  { label: "1月", value: "1M" },
  { label: "3月", value: "3M" },
  { label: "6月", value: "6M" },
  { label: "1年", value: "1Y" },
  { label: "3年", value: "3Y" },
  { label: "5年", value: "5Y" },
  { label: "成立以来", value: "ALL" }
] as const;

export type CompareRange = (typeof COMPARE_RANGES)[number]["value"];

/** 缺数一律「—」，不补 0 */
export function formatCompareValue(
  value: number | string | null | undefined,
  unit?: string
): string {
  if (value == null || value === "") return "—";
  if (typeof value === "string") return value;
  const num = Number.isFinite(value) ? value : NaN;
  if (!Number.isFinite(num)) return "—";
  const text = Number.isInteger(num) ? String(num) : num.toFixed(2);
  return unit === "%" ? `${text}%` : unit ? `${text}${unit}` : text;
}

export function verdictOf(row: CompareTableRow, index: number) {
  return row.verdict?.[index] ?? null;
}

/** 走势图：区间起点归一到 100，取 CSS 变量（--chart-01..08） */
export interface TrendLine {
  key: string;
  colorVar: string;
  d: string;
  endValue: number | null;
}

export interface TrendGeometry {
  lines: TrendLine[];
  min: number;
  max: number;
  xLabels: string[];
  width: number;
  height: number;
}

export function normalizeSeries(
  points: [string, number][]
): [string, number][] {
  const valid = points.filter(
    (p): p is [string, number] =>
      Array.isArray(p) &&
      typeof p[0] === "string" &&
      typeof p[1] === "number" &&
      Number.isFinite(p[1])
  );
  if (!valid.length) return [];
  const base = valid[0][1];
  if (!base) return [];
  return valid.map(([d, v]) => [d, (v / base) * 100]);
}

export function buildTrendGeometry(
  result: CompareResult,
  dotTokens: readonly string[],
  width = 720,
  height = 210
): TrendGeometry | null {
  const series = result.trend?.series;
  if (!series?.length) return null;
  const normalized = series
    .map((s, i) => ({
      key: s.key,
      colorVar: dotTokens[i % dotTokens.length],
      points: normalizeSeries(s.points as [string, number][])
    }))
    .filter(s => s.points.length > 0);
  if (!normalized.length) return null;

  const all = normalized.flatMap(s => s.points.map(p => p[1]));
  const pad = Math.max(2, (Math.max(...all) - Math.min(...all)) * 0.08);
  const min = Math.min(...all) - pad;
  const max = Math.max(...all) + pad;
  const span = max - min || 1;
  const plotLeft = 8;
  const plotRight = width - 8;
  const plotTop = 10;
  const plotBottom = height - 26;

  const xOf = (i: number, total: number) =>
    total <= 1
      ? plotLeft
      : plotLeft + ((plotRight - plotLeft) * i) / (total - 1);
  const yOf = (v: number) =>
    plotBottom - ((v - min) / span) * (plotBottom - plotTop);

  const lines: TrendLine[] = normalized.map(s => ({
    key: s.key,
    colorVar: `var(${s.colorVar})`,
    d: s.points
      .map(
        (p, i) =>
          `${i === 0 ? "M" : "L"}${xOf(i, s.points.length).toFixed(1)},${yOf(p[1]).toFixed(1)}`
      )
      .join(" "),
    endValue: s.points[s.points.length - 1]?.[1] ?? null
  }));

  const ref = normalized.reduce((a, b) =>
    a.points.length >= b.points.length ? a : b
  );
  const xLabels = [
    ref.points[0]?.[0] ?? "",
    ref.points[ref.points.length - 1]?.[0] ?? ""
  ].filter(Boolean);
  return { lines, min, max, xLabels, width, height };
}

/** 100 基准虚线（归一化走势的固定参照） */
export function baselineY(geo: TrendGeometry): number | null {
  if (geo.min > 100 || geo.max < 100) return null;
  const span = geo.max - geo.min || 1;
  const plotTop = 10;
  const plotBottom = geo.height - 26;
  return plotBottom - ((100 - geo.min) / span) * (plotBottom - plotTop);
}

export function blockHint(block: CompareBlock): string {
  if (block.reason) return block.reason;
  if (!block.rows?.length && !block.cells?.length) return "暂无可对比数据";
  return "";
}
