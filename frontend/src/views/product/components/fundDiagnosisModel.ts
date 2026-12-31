import type { FundPerformanceResult } from "@/api/products";

/**
 * 五维基金诊断的展示模型（#1968）。
 *
 * 五个维度统一来自 `fund-performance` 的**同类内分位**（0–100，越大越好）：
 * - 收益能力：年化收益同类分位；
 * - 抗风险：最大回撤同类分位（回撤越浅分位越高）；
 * - 性价比：夏普 / 索提诺同类分位均值；
 * - 持有胜率：滚动月频正收益窗口占比的同类分位；
 * - 稳定性：年化波动率（越低分位越高）与波回比同类分位均值。
 *
 * 缺分位（同类样本不足 / 字段缺失）时该维度为 `null`，不补 0、不画假点。
 */
export type RadarDimensionKey =
  "return" | "risk" | "value" | "win" | "stability";

export interface RadarDimension {
  key: RadarDimensionKey;
  label: string;
  score: number | null;
  /** 该维度由哪些分位键合成（口径提示用） */
  metrics: readonly string[];
  basisNote: string;
}

const DIMENSION_SPECS: readonly {
  key: RadarDimensionKey;
  label: string;
  metrics: readonly string[];
  basisNote: string;
}[] = [
  {
    key: "return",
    label: "收益能力",
    metrics: ["annual_return"],
    basisNote: "年化收益在同类中的分位"
  },
  {
    key: "risk",
    label: "抗风险",
    metrics: ["max_drawdown"],
    basisNote: "最大回撤在同类中的分位（回撤越浅越高）"
  },
  {
    key: "value",
    label: "性价比",
    metrics: ["sharpe", "sortino"],
    basisNote: "夏普与索提诺同类分位的均值"
  },
  {
    key: "win",
    label: "持有胜率",
    metrics: ["win_rate"],
    basisNote: "滚动月频正收益窗口占比的同类分位"
  },
  {
    key: "stability",
    label: "稳定性",
    metrics: ["annual_volatility", "return_drawdown_ratio"],
    basisNote: "年化波动率与波回比同类分位的均值（波动越低越高）"
  }
];

function scoreOf(
  pcts: Record<string, number> | null | undefined,
  metrics: readonly string[]
): number | null {
  if (!pcts) return null;
  const values = metrics
    .map(key => pcts[key])
    .filter((v): v is number => typeof v === "number" && Number.isFinite(v));
  if (!values.length) return null;
  const mean = values.reduce((sum, v) => sum + v, 0) / values.length;
  return Math.max(0, Math.min(100, Math.round(mean)));
}

export function fundRadarDimensions(
  perf: FundPerformanceResult | null | undefined
): RadarDimension[] {
  const pcts =
    perf &&
    perf.fund_kind === "fund" &&
    perf.applicable &&
    perf.peer_percentiles
      ? perf.peer_percentiles
      : null;
  return DIMENSION_SPECS.map(spec => ({
    key: spec.key,
    label: spec.label,
    score: scoreOf(pcts, spec.metrics),
    metrics: spec.metrics,
    basisNote: spec.basisNote
  }));
}

/** 五个维度都有分位时才绘制雷达（缺点的多边形会被误读成「这项得 0 分」） */
export function radarReady(dimensions: RadarDimension[]): boolean {
  return dimensions.length > 0 && dimensions.every(item => item.score !== null);
}

function levelText(score: number): string {
  if (score >= 75) return "位于同类前列";
  if (score >= 50) return "位于同类中上";
  if (score >= 25) return "位于同类中下";
  return "位于同类靠后";
}

/**
 * 一句话结论：只复述分位与当前回撤事实，不输出买卖建议。
 * 可用维度少于 3 个时不下结论（样本撑不起判断）。
 */
export function fundDiagnosisConclusion(
  perf: FundPerformanceResult | null | undefined,
  dimensions: RadarDimension[]
): string {
  const available = dimensions
    .filter(
      (item): item is RadarDimension & { score: number } => item.score !== null
    )
    .sort((a, b) => b.score - a.score);
  if (available.length < 3) {
    return "同类分位样本不足，暂不生成诊断结论。";
  }
  // 2026-12-31：分位条上线后分数在条旁直观可读，结论里不再复述「（N 分）」
  // 避免同一数字出现两次；档位文案（前列 / 中上 / 中下 / 靠后）保留。
  const top = available[0];
  const low = available[available.length - 1];
  let text = `同类分位看，${top.label}${levelText(top.score)}，${low.label}${levelText(low.score)}。`;
  if (perf?.current_drawdown != null) {
    if (Math.abs(perf.current_drawdown) < 0.005) {
      text += "当前净值接近区间新高。";
    } else {
      text += `当前较区间高点回撤 ${Math.abs(perf.current_drawdown).toFixed(2)}%。`;
    }
  }
  return text;
}

export const FUND_RADAR_INFO =
  "五个维度统一取同类内分位（0–100，越高越好）：收益能力看年化收益；抗风险看最大回撤；性价比取夏普与索提诺均值；持有胜率看滚动月频正收益窗口占比；稳定性取年化波动率与波回比均值。同类样本不足的维度显示「—」，不补 0。";
