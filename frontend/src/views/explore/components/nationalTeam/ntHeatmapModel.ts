/**
 * 全历史信号热力图的纯函数（无 Vue / IO，单测直测）。
 *
 * 从 NtAnomalyBoard.vue 抽出，既让组件保持在 400 行体积门禁内，
 * 也让「颜色映射 / 悬停文案 / 稀疏日期刻度」三处判据可独立回归。
 */
import { zLevel } from "@/utils/fundfofSources";

/** 当日类别 z → 单元格底色：红申购 / 绿赎回，越深越极端。 */
export function cellStyle(z: number | null): Record<string, string> {
  if (z == null) return { background: "var(--border-light)" };
  const a = Math.min(1, Math.abs(z) / 6);
  const alpha = 0.25 + a * 0.6;
  const rgb = z >= 0 ? "227, 79, 56" : "22, 160, 106";
  return { background: `rgba(${rgb}, ${alpha.toFixed(2)})` };
}

/** 单元格悬停 / 无障碍文案。 */
export function levelText(z: number | null): string {
  if (z == null) return "无数据";
  return `${z > 0 ? "+" : ""}${z.toFixed(1)}σ ${zLevel(z)}`;
}

/**
 * 顶部只留约 6 个日期刻度。
 * 原先每列一个竖排日期，在 5px 列宽里必然挤成一团；刻度文字绝对定位，
 * 不参与列宽计算，格子才能铺满容器。
 */
export function axisTickStep(count: number): number {
  return Math.max(1, Math.ceil(count / 6));
}

export function isAxisTick(k: number, count: number): boolean {
  const last = count - 1;
  return k === 0 || k === last || k % axisTickStep(count) === 0;
}
