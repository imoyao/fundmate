// frontend/src/views/asset/watchlist/evidenceAlignment.ts
// P6-3 自选页「利益一致性」事实筛选/排序与经理报告入口（#4196）。
// 「利益一致性」只表示定期报告是否披露基金经理自持份额区间这一客观事实，
// 不推导主观评价；未披露行恒排末尾，不把「未披露」当 0。
import { managerSymbol } from "@/utils/productIdentity";
import type { FundEvidenceSummary } from "@/api/products/fundEvidence";
import type { WatchlistItem } from "@/api/types";

export const EVIDENCE_ALIGNMENT_SORT_KEY = "evidence_alignment";

export function evidenceOf(row: WatchlistItem): FundEvidenceSummary | null {
  const ev = (row as unknown as Record<string, unknown>).evidence;
  return (ev as FundEvidenceSummary | null | undefined) ?? null;
}

/** 排序键：已披露经理自持区间时取区间下限（万份），否则 null（恒排末尾） */
export function alignmentValueOf(row: WatchlistItem): number | null {
  const ev = evidenceOf(row);
  if (!ev?.alignment_disclosed) return null;
  return ev.manager_holding_lower_wan ?? 0;
}

/** 行对应的经理编码：经理品类取自身 symbol，基金品类取现任经理列表首位 */
export function resolveReportMgrCode(row: WatchlistItem): string | null {
  if (row.asset_type?.toLowerCase() === "manager" && row.symbol) {
    return managerSymbol(row.symbol);
  }
  const managers = (row as unknown as Record<string, unknown>).fund_managers as
    { code?: string; name?: string; is_current?: boolean }[] | null | undefined;
  const current =
    managers?.find(m => m?.code && m.is_current !== false) ?? managers?.[0];
  return current?.code ? managerSymbol(current.code) : null;
}

/** 自选行直达经理研究报告页的路由（requiresAuth 由路由守卫接管） */
export function managerReportRouteOf(row: WatchlistItem): string | null {
  const code = resolveReportMgrCode(row);
  return code ? `/manager/${code}/report` : null;
}
