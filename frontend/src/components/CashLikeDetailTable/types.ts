/**
 * 类现金明细表的一行（`CashLikeDetailTable` 入参）。
 *
 * 结构上是 `api/summary.CashLikeItem`（全面盘点，含 ledger_id / ledger_name）与
 * `composables/ledger/types.CashLikeBreakdownRow`（账户详情，单账户）的公共子集；
 * 共享组件只依赖这里的字段，不反向依赖任一页面的类型。
 */
export interface CashLikeDetailRow {
  name: string;
  symbol?: string | null;
  asset_type?: string | null;
  asset_type_label?: string;
  /** 本金净额（元） */
  net_amount: number;
  /** 累计收益（元） */
  income_amount: number;
  /** 本金 + 收益（元） */
  total_amount: number;
  txn_count: number;
  /** 归属账户名（仅跨账户视图有值） */
  ledger_name?: string;
}
