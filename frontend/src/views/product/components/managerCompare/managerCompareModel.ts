/**
 * 经理横向对比的展示模型（#1945 · #1941 P1）：纯函数，可单测。
 *
 * 口径纪律：
 * - 所有 null 一律「—」，不补 0、不把缺数说成「更差」；
 * - **不排序、不算胜出项数、不出「谁更好」**——只把每位经理的客观数值并排；
 * - 指标方向读后端下发的 `metric_directions`（权威表），前端不重抄方向表。
 */
import type {
  ManagerCompareColumn,
  ManagerCompareResult,
  ManagerOverlapPair,
  ManagerRiskSnapshot,
  ManagerStyleDrift
} from "@/api/products/managerCompare";

export const DASH = "—";

/**
 * `MGR_xxx` → 裸 `mgr_code`（统一小写）；非经理 / 空串返回空串。
 *
 * 语义与后端 `services/manager/manager_code.bare_manager_code` 一致——前端这份只用于
 * 「已选 chips」的去重与人员判定，**发请求时仍原样透传、由后端归一**（不两边各剥一半）。
 */
export function bareCode(raw: string | null | undefined): string {
  const text = (raw || "").trim();
  if (!text) return "";
  const stripped = text.toUpperCase().startsWith("MGR_") ? text.slice(4) : text;
  return stripped.toLowerCase();
}
export const MAX_MANAGERS = 4;
export const MIN_MANAGERS = 2;

/** 对比表里展示的快照指标（顺序即行顺序；与 fund_compare 同一批字段名） */
export const COMPARE_METRIC_ROWS: {
  key: string;
  label: string;
  percent: boolean;
}[] = [
  { key: "annual_return", label: "年化收益", percent: true },
  { key: "ret_1y", label: "近1年", percent: true },
  { key: "annual_volatility", label: "年化波动", percent: true },
  { key: "max_drawdown", label: "最大回撤", percent: true },
  { key: "sharpe", label: "夏普", percent: false },
  { key: "calmar", label: "卡玛", percent: false },
  { key: "win_rate", label: "胜率", percent: true }
];

export interface CompareMetricRow {
  key: string;
  label: string;
  /** 每列一个格（与 `managers` 同序），缺数即「—」 */
  cells: string[];
  /** 该指标「数值越大越好」吗（来自后端方向表；缺省为 true） */
  higherBetter: boolean;
}

function metricText(
  value: number | null | undefined,
  percent: boolean
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return DASH;
  return `${value.toFixed(2)}${percent ? "%" : ""}`;
}

function snapshotOf(column: ManagerCompareColumn): ManagerRiskSnapshot | null {
  return column.risk ?? null;
}

/** 指标 × 经理 的对比矩阵行；任一经理无快照时该格自然落到「—」 */
export function compareMetricRows(
  managers: ManagerCompareColumn[],
  directions: Record<string, boolean>
): CompareMetricRow[] {
  return COMPARE_METRIC_ROWS.map(row => ({
    key: row.key,
    label: row.label,
    higherBetter: directions[row.key] !== false,
    cells: managers.map(column => {
      const snapshot = snapshotOf(column);
      const value = snapshot?.metrics?.[row.key];
      return metricText(value, row.percent);
    })
  }));
}

/** 同类分位 → 「同类前 X%」；缺分位给「—」（样本不足时后端不下发） */
export function percentileText(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return DASH;
  const ahead = Math.max(1, Math.round(100 - value));
  return `同类前 ${ahead}%`;
}

/** 代表作：名称 + 任期年化 + 任期天数（缺哪项就只说有的，不补 0） */
export interface RepresentativeView {
  fundCode: string;
  fundName: string;
  annualizedText: string;
  tenureText: string;
  hasFund: boolean;
}

export function representativeView(
  column: ManagerCompareColumn
): RepresentativeView {
  const rep = column.representative;
  if (!rep) {
    return {
      fundCode: "",
      fundName: "",
      annualizedText: DASH,
      tenureText: DASH,
      hasFund: false
    };
  }
  const annualized =
    rep.annualized_return == null || !Number.isFinite(rep.annualized_return)
      ? DASH
      : `${rep.annualized_return > 0 ? "+" : ""}${(rep.annualized_return * 100).toFixed(2)}%`;
  const years = rep.tenure_days / 365;
  return {
    fundCode: rep.fund_code,
    fundName: rep.fund_name,
    annualizedText: annualized,
    tenureText: rep.tenure_days ? `${years.toFixed(1)} 年` : DASH,
    hasFund: true
  };
}

/** 风格 DNA：标签短文案数组（后端已按维度排序；缺席维度不产出） */
export function styleLabelsText(column: ManagerCompareColumn): string[] {
  return (column.style_labels ?? []).map(label => label.label);
}

/** 规模/资历一组展示格：缺数一律「—」 */
export interface ColumnFacts {
  scaleText: string;
  tenureText: string;
  fundCountText: string;
  bestReturnText: string;
}

export function columnFacts(column: ManagerCompareColumn): ColumnFacts {
  return {
    scaleText: column.scale_display?.text ?? DASH,
    tenureText: column.tenure_display?.text ?? DASH,
    fundCountText: column.fund_count ? `${column.fund_count} 只` : DASH,
    bestReturnText: column.best_return_display?.text ?? DASH
  };
}

/** 风格漂移摘要：主导风格变化 + 切换次数；不可用时给原因 */
export interface DriftSummary {
  available: boolean;
  headline: string;
  detail: string;
}

export function driftSummary(drift: ManagerStyleDrift | null): DriftSummary {
  if (!drift || !drift.available) {
    return {
      available: false,
      headline: drift?.reason || "暂无风格序列",
      detail: ""
    };
  }
  const from = drift.first_dominant ?? DASH;
  const to = drift.latest_dominant ?? DASH;
  const headline = drift.switched ? `${from} → ${to}` : `维持 ${to}`;
  const spans =
    drift.first_period && drift.latest_period
      ? `${drift.first_period} ~ ${drift.latest_period}`
      : "";
  const detailParts = [`${drift.point_count} 个时点`];
  if (spans) detailParts.push(spans);
  if (drift.switch_count > 0) detailParts.push(`切换 ${drift.switch_count} 次`);
  return { available: true, headline, detail: detailParts.join(" · ") };
}

/** 风格漂移序列（时间升序）：给 sparkline/列表用，按序列顺序输出 */
export function driftSeries(drift: ManagerStyleDrift | null): string[] {
  if (!drift?.available) return [];
  return (drift.series ?? [])
    .map(point => point.dominant)
    .filter((value): value is string => Boolean(value));
}

/** 两两重仓重叠摘要 */
export interface OverlapSummary {
  available: boolean;
  /** 共同重仓 N 只 · 加权重叠 X% · 重合度 Y% */
  text: string;
  reason: string;
  commonHoldings: { name: string; ratioA: string; ratioB: string }[];
}

function pct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return DASH;
  return `${value.toFixed(digits)}%`;
}

export function overlapSummary(pair: ManagerOverlapPair): OverlapSummary {
  if (!pair.available) {
    return {
      available: false,
      text: "",
      reason: pair.reason || "暂不可比",
      commonHoldings: []
    };
  }
  const common = pair.common_count ?? 0;
  const jaccardPct =
    pair.jaccard == null ? DASH : `${(pair.jaccard * 100).toFixed(0)}%`;
  const text =
    common > 0
      ? `共同重仓 ${common} 只 · 加权重叠 ${pct(pair.weighted_overlap)} · 重合度 ${jaccardPct}`
      : "无共同重仓";
  return {
    available: true,
    text,
    reason: "",
    commonHoldings: (pair.common_holdings ?? []).map(h => ({
      name: h.stock_name || h.stock_code,
      ratioA: pct(h.ratio_a),
      ratioB: pct(h.ratio_b)
    }))
  };
}

/** 已选经理集合的增删（上限 4 位；已在集合里的不重复加） */
export function toggleManagerCode(
  codes: string[],
  code: string
): { codes: string[]; reason: string } {
  const normalized = code.trim().toLowerCase();
  if (!normalized) return { codes, reason: "" };
  if (codes.includes(normalized)) {
    return { codes: codes.filter(item => item !== normalized), reason: "" };
  }
  if (codes.length >= MAX_MANAGERS) {
    return { codes, reason: `最多对比 ${MAX_MANAGERS} 位经理` };
  }
  return { codes: [...codes, normalized], reason: "" };
}

/** 是否已经够发对比请求（≥2 位） */
export function canCompare(codes: string[]): boolean {
  return codes.length >= MIN_MANAGERS && codes.length <= MAX_MANAGERS;
}

/** 柱状条宽度：相对本行最大绝对值（同轨同刻度，缺数 0） */
export function metricBarPercent(
  value: number | null | undefined,
  rowMax: number
): number {
  if (value === null || value === undefined || !Number.isFinite(value))
    return 0;
  if (rowMax <= 0) return 0;
  return Math.min(100, (Math.abs(value) / rowMax) * 100);
}

/** 对比结果整体是否可用（后端至少返回 2 列才算） */
export function hasCompareData(
  data: ManagerCompareResult | null | undefined
): boolean {
  return !!data && (data.managers?.length ?? 0) >= MIN_MANAGERS;
}
