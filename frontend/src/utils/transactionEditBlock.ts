/**
 * 交易行「编辑」置灰判据（全站唯一来源）。
 *
 * 后端 `PATCH /api/ledgers/<lid>/transactions/<tid>/` 只接受**已归属账本**的流水
 * （要按 ledger 校验可见性 + 写审计），所以 `ledger_id` 为空的孤儿行只能先归入账户。
 * 返回空串 = 可编辑；非空 = 置灰原因（同一句同时给行内 tooltip）。
 *
 * 不判「卖出 / 分红 / 买入」类型：这些都能编辑（分红方式、金额、日期、备注）。
 * 转托管腿的额外拦截由 `TransactionTable/model.ts` 的 `transferEditBlockedReason` 兜底。
 */
export function transactionEditBlockReason(row: {
  ledger_id?: number | null;
}): string {
  if (row.ledger_id == null) {
    return "这笔流水还没归属账本，先在账户管理页「未归置数据」归入，再来编辑";
  }
  return "";
}
