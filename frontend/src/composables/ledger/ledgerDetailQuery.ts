export type LedgerDetailTab = "holdings" | "transactions";

/** 账本详情深链：只认 `tab=transactions`，其余落回默认持仓 Tab。 */
export function ledgerDetailTabFromQuery(raw: unknown): LedgerDetailTab {
  return raw === "transactions" ? "transactions" : "holdings";
}

/** 账本详情深链的搜索词（来自其他页「去该账本查看」）。 */
export function ledgerDetailSearchFromQuery(raw: unknown): string {
  return typeof raw === "string" ? raw.trim() : "";
}
