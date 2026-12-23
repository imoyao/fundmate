/**
 * 组合持有成本与风险面板的纯展示逻辑（#1941）。
 *
 * 判据纪律：**缺数一律「—」，不补 0**；「算不出来」与「正好是 0」必须分开——
 * 后端 `available=false` 时显示后端 `reason`，不是渲染一排 0。
 */
import type {
  PortfolioCostData,
  PortfolioRiskData
} from "@/api/portfolioChecks";

/** 百分比：值为百分数（不是 0~1 小数），缺数统一「—」 */
export function fmtPct(value: number | null | undefined, digits = 2): string {
  return value == null ? "—" : `${value.toFixed(digits)}%`;
}

/** 数值：`digits` 位小数，缺数统一「—」 */
export function fmtNum(value: number | null | undefined, digits = 2): string {
  return value == null ? "—" : value.toFixed(digits);
}

/** 面板三态：算不出来 / 取数失败 / 可算 */
export type CostRiskPanelState = "error" | "degraded" | "ready";

export function resolveCostRiskState(
  cost: PortfolioCostData | null | undefined,
  risk: PortfolioRiskData | null | undefined
): CostRiskPanelState {
  if (cost?.degraded === true || risk?.degraded === true) return "degraded";
  return "ready";
}

/** 缺费率基金的一行说明（不归一化，覆盖率照实） */
export function describeMissingFees(
  cost: PortfolioCostData | null | undefined
): string {
  const count = cost?.missing_count ?? 0;
  if (!count) return "";
  return `${count} 只基金运作费率未入库（分母不归一化，覆盖率照实）`;
}

/** 组合风险样本行：样本数 + 截至日 */
export function describeRiskSample(
  risk: PortfolioRiskData | null | undefined
): string {
  const samples = risk?.sample_returns ?? 0;
  return `样本 ${samples} 个日收益 · 截至 ${risk?.as_of ?? "—"}`;
}
