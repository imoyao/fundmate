import type { RouteLocationRaw } from "vue-router";

/** 账本详情 → 交易记录 Tab，按产品代码筛选；抽屉头部的账本跳转也走这里。 */
export function ledgerTransactionsRoute(
  ledgerId: number | null | undefined,
  symbol?: string | null
): RouteLocationRaw | null {
  if (ledgerId == null) return null;
  const code = symbol?.trim();
  return {
    name: "LedgerDetail",
    params: { id: String(ledgerId) },
    query: { tab: "transactions", ...(code ? { search: code } : {}) }
  };
}

/** 补建已清仓持仓后的定位入口：账本详情 → 交易记录 Tab，按产品代码筛选。 */
export function settleClearedLedgerRoute(
  ledgerId: number | null | undefined,
  symbol?: string | null
): RouteLocationRaw | null {
  return ledgerTransactionsRoute(ledgerId, symbol);
}
