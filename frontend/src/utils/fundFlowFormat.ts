/**
 * 主力净流入金额的单一展示口径（元 → 亿 / 万自适应）。
 *
 * 原来这段格式化内联在 `columnRenderers.renderFundFlow` 里；抽屉的品类信息分区
 * 也要显示同一个字段，抽成纯函数后表格与抽屉共用，避免两处各写一遍导致
 * 「同一个数字两种写法」。方向着色仍由调用方按 A 股习惯（红=净流入 / 绿=净流出）决定。
 */
export function formatFundFlowAmount(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return "—";
  const abs = Math.abs(value);
  if (abs >= 1e8) return `${(value / 1e8).toFixed(2)}亿`;
  return `${Math.round(value / 1e4)}万`;
}
