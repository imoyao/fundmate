/**
 * 同类百分位榜的**纯展示口径**（不依赖 Vue / router / http，便于单测）。
 * 百分位原值由后端给出（0~100，越高越靠前），前端只格式化，不筛选、不排序、不重算总分。
 */
import type { ManagerScoreKey, ManagerScoreRow } from "@/api/managerScoreBoard";

export { managerRoute } from "./blackhorseDisplay";

export interface ManagerScoreDimension {
  key: ManagerScoreKey;
  label: string;
}

/** 列顺序与后端 HTBR_ASPECTS 同序：综合在前，能力维度在后 */
export const MANAGER_SCORE_DIMENSIONS: readonly ManagerScoreDimension[] = [
  { key: "overall", label: "综合百分位" },
  { key: "profitability", label: "盈利能力" },
  { key: "stability", label: "业绩稳定性" },
  { key: "stock_selection", label: "选股能力" },
  { key: "timing", label: "择时能力" },
  { key: "risk_control", label: "风险控制" },
  { key: "individual", label: "个人能力" }
];

/** 同类百分位：保留一位小数并带 %；缺失 / 非有限值显示「—」，不拿 0 冒充。 */
export function formatScorePercentile(
  value: number | null | undefined
): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${value.toFixed(1)}%`;
}

/** 行内某一维的原始百分位；缺失 / 非有限值 → null（交给展示层写「—」）。 */
export function scoreOf(
  row: ManagerScoreRow,
  key: ManagerScoreKey
): number | null {
  const value = row.scores?.[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** 行列取值：缺失维度（null）显示「—」。 */
export function formatRowScore(
  row: ManagerScoreRow,
  key: ManagerScoreKey
): string {
  return formatScorePercentile(scoreOf(row, key));
}

/**
 * 榜内人数文案：`total` 是达标真实人数，`shown` 是接口截断后实际返回的行数。
 * 两者不一致时如实写明「共 N 位 · 展示前 M 位」，不把截断后的条数说成全部。
 */
export function boardCountText(
  total: number | null | undefined,
  shown: number
): string {
  const totalCount =
    typeof total === "number" && Number.isFinite(total)
      ? Math.max(0, Math.trunc(total))
      : 0;
  const shownCount =
    typeof shown === "number" && Number.isFinite(shown)
      ? Math.max(0, Math.trunc(shown))
      : 0;
  if (totalCount > shownCount) {
    return `共 ${totalCount} 位 · 展示前 ${shownCount} 位`;
  }
  return `共 ${totalCount} 位`;
}

/** 百分位单元格悬停：综合列补综合排名，所有列补该经理的百分位截止日。 */
export function scoreTitle(
  row: ManagerScoreRow,
  key: ManagerScoreKey
): string | undefined {
  const parts: string[] = [];
  if (
    key === "overall" &&
    typeof row.overall_rank === "number" &&
    Number.isFinite(row.overall_rank) &&
    typeof row.overall_peer_count === "number" &&
    Number.isFinite(row.overall_peer_count)
  ) {
    parts.push(
      `综合排名 第 ${row.overall_rank} 名 · 共 ${row.overall_peer_count} 人`
    );
  }
  if (row.as_of) parts.push(`百分位数据截至 ${row.as_of}`);
  return parts.length ? parts.join("；") : undefined;
}

/** 榜内序号前三名的金银铜意色（局部变量由组件 `.ms-board` 自持）。 */
export function medalClass(rank: number): string {
  if (!Number.isInteger(rank) || rank < 1 || rank > 3) return "";
  return ["", "ms-medal--gold", "ms-medal--silver", "ms-medal--bronze"][rank];
}
