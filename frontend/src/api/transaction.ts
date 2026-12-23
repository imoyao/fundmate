import { http } from "@/utils/http";

export interface DeleteTransactionResult {
  deleted_count: number;
  is_transfer_group: boolean;
  orphan_leg: boolean;
  group_no: string | null;
  affected_position_ids: number[];
}

/** 删除单条交易流水（端点已迁至 transactions 域：DELETE /api/transactions/<id>/）
 *  转托管腿会连同同组两腿一起删除，返回体说明实际删除条数与是否孤立残留。 */
export function deleteTransaction(transactionId: number) {
  return http.request<{
    message: string;
    data: DeleteTransactionResult | null;
  }>("delete", `/api/transactions/${transactionId}/`);
}
