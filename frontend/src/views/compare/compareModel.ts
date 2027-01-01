/**
 * 对比页纯函数：格式化、优/接近标记、SVG 走势路径计算。
 * 方向/verdict 全部来自服务端权威表，这里只做呈现，不重抄方向表、不打分、不排序。
 * trend 点已由服务端归一化到 100（窗口起点），前端不二次归一化。
 */
import type {
  CompareBlock,
  CompareResult,
  CompareTableRow,
  CompareTrend
} from "@/api/products/compare";

export const COMPARE_RANGES = [
  { label: "1月", value: "1M" },
  { label: "3月", value: "3M" },
  { label: "6月", value: "6M" },
  { label: "1年", value: "1Y" },
  { label: "3年", value: "3Y" },
  { label: "5年", value: "5Y" },
  // 「全部」= 全历史（基金可在线补全、不落库；见 design §10.2）
  { label: "全部", value: "ALL" }
] as const;

export type CompareRange = (typeof COMPARE_RANGES)[number]["value"];

/** 切换区间时只替换「全部」历史说明，避免重复追加旧区间的 caveat */
export function mergeTrendCaveat(
  caveats: string[],
  caveat: string | null
): string[] {
  const kept = (caveats || []).filter(
    c => !c.startsWith("「全部」按") && !c.startsWith("「全部」以代表作")
  );
  return caveat ? [...kept, caveat] : kept;
}

/** 缺数一律「—」，不补 0 */
export function formatCompareValue(
  value: number | string | null | undefined,
  unit?: string | null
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

/**
 * 单元格数值文本（不含单位）：数字与单位分开渲染，窄屏时单位可换行、字号更小。
 * 文本类事实（成立日 / 公司 / 代表作）原样返回，不补单位、不改写。
 */
export function valueText(value: number | string | null | undefined): string {
  if (value == null || value === "") return "—";
  if (typeof value === "string") return value;
  const num = Number.isFinite(value) ? value : NaN;
  if (!Number.isFinite(num)) return "—";
  return Number.isInteger(num) ? String(num) : num.toFixed(2);
}

/**
 * 重仓重叠矩阵的热力底色：把 0–100 的重叠度映射成分类色透明度。
 * 用 `color-mix` 而不是硬编码 rgba——颜色只从 token 取（design.md 禁硬编码 hex）。
 */
export function heatStyle(
  value: number | null | undefined
): Record<string, string> {
  if (value == null || !Number.isFinite(value)) return {};
  const ratio = Math.max(0, Math.min(100, value)) / 100;
  const alpha = Math.round(ratio * 45);
  return {
    backgroundColor: `color-mix(in srgb, var(--cat-01) ${alpha}%, transparent)`
  };
}

/** 单元格单位：只对数值追加（文本事实已自带语义，不追加单位） */
export function valueUnit(
  value: number | string | null | undefined,
  unit?: string | null
): string {
  if (value == null || value === "" || typeof value !== "number" || !unit) {
    return "";
  }
  return unit;
}

/** 走势图：直接读服务端归一化到 100 的序列，取分类色令牌（--cat-01..08） */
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

export function buildTrendGeometry(
  result: CompareResult,
  dotTokens: readonly string[],
  width = 720,
  height = 210
): TrendGeometry | null {
  const trend: CompareTrend | null | undefined = result.trend;
  if (!trend?.available || !trend.series?.length) return null;
  const normalized = trend.series
    .map((s, i) => ({
      key: s.key,
      colorVar: dotTokens[i % dotTokens.length],
      points: (s.points || []).filter(
        (p): p is [string, number] =>
          Array.isArray(p) &&
          typeof p[0] === "string" &&
          typeof p[1] === "number" &&
          Number.isFinite(p[1])
      )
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
  if (block.caveats?.length) return block.caveats.join("；");
  if (!block.rows?.length && !block.cells?.length) return "暂无可对比数据";
  return "";
}

/* ── 「准备中」双态空态（#4305）：区分「后台正在补」与「确实没有」 ────────── */

/** 骨架屏展示时长：超过后缺数格降级为提示语，轮询继续（不死骨架） */
export const PREPARING_TIMEOUT_MS = 8000;
/** 局部轮询节奏与上限：只重拉对比接口替换 result，不整页刷新 */
export const PENDING_POLL_INTERVAL_MS = 4000;
export const PENDING_POLL_MAX = 6;

/** pending 列 key → 列下标（values 与 columns 严格同序，缺数格按列对齐） */
export function pendingColumnIndices(
  columns: { key: string }[],
  pendingKeys: string[]
): number[] {
  if (!pendingKeys.length) return [];
  const pending = new Set(pendingKeys);
  return columns
    .map((col, i) => (pending.has(col.key) ? i : -1))
    .filter(i => i >= 0);
}

/** 缺数格判据：列在 pending 中且值为 null。非 pending 列的 null =「确实没有」，照常显「—」 */
export function isPendingCell(
  columnIndex: number,
  value: number | string | null | undefined,
  pendingIndices: number[]
): boolean {
  return value == null && pendingIndices.includes(columnIndex);
}
