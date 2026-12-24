// 中欧财富/qiangungun「本周值得投」行业投资分的展示纯函数。
// 语义纪律：score 是投资价值分（高=相对更值得投），不是估值温度——
// 不套温度档色标，不映射「偏低/适中/偏高」，只透出上游七档建议文案。

/** 上游七档建议 → 语义色（克制：只用中性/强调两族，不抢主数字） */
export function scoreInkVar(advice: string): string {
  if (/推荐|看好/.test(advice)) return "--brand-ink";
  if (/谨慎|观望/.test(advice)) return "--text-secondary";
  return "--text-primary";
}

/** 数字突出但不突兀：始终 tabular-nums，不做花哨渐变 */
export function formatScore(score: number | null): string {
  if (score === null || !Number.isFinite(score)) return "—";
  return score.toFixed(0);
}

/** 相对上次快照的变化：只显示有值且非零的，符号中文前缀 */
export function formatChange(change: number | null): string {
  if (change === null || !Number.isFinite(change) || change === 0) return "";
  return `${change > 0 ? "+" : ""}${change.toFixed(0)} 分`;
}

/** 已累积天数提示（<2 天不出趋势承诺） */
export function historyText(days: number): string {
  if (!Number.isFinite(days) || days < 2) return "";
  return `已累积 ${days} 天`;
}
