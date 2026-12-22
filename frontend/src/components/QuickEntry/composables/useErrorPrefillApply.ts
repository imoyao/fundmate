/**
 * 错误行补录 → 表单字段回填（设计 docs/design/error-row-prefill.md §3.4）。
 *
 * 与 `#2305 重记一笔` 的关系：同样的「程序化初始值 → 回填后 markFormClean」
 * 范式，但来源与字段集不同（那个只带产品+账户，这里带 raw 解出的数值）。
 *
 * 为什么分成 Buy / Sell 两个函数：两边金额字段不同构——
 * - 买入：`buyAmount`（金额为主量，份额由金额⇄份额联动反算）；
 * - 卖出：`quantity × price` 是金额来源（没有独立的 amount 字段）。
 * 共用 `applyIdentity` 保证身份字段（账户/代码/名称/日期/费用）只写一份。
 */
import type { ErrorRowPrefill } from "@/views/asset/investment/mcp-import/components/errorPrefill";

interface IdentityForm {
  ledger_id: number | null;
  symbol: string;
  name: string;
  trade_date: string;
  fee: number | undefined;
}

interface BuyFormLike extends IdentityForm {
  type?: string;
  buyAmount: number | undefined;
  price: number | undefined;
}

interface SellFormLike extends IdentityForm {
  quantity: number | undefined;
  price: number | undefined;
}

/** 身份字段：空值不覆盖表单默认值（错误原因就是上游字段不可解析） */
function applyIdentity(form: IdentityForm, data: ErrorRowPrefill): void {
  if (data.ledgerId !== null) form.ledger_id = data.ledgerId;
  if (data.symbol) form.symbol = data.symbol;
  if (data.name) form.name = data.name;
  if (data.tradeDate) form.trade_date = data.tradeDate;
  if (data.fee !== undefined) form.fee = data.fee;
}

/** 买入：金额来自 raw.entryMoney；份额交给 useBuySharesLinkage 反算，不硬塞 */
export function applyErrorPrefillToBuy(
  form: BuyFormLike,
  data: ErrorRowPrefill
): void {
  applyIdentity(form, data);
  if (data.assetType) form.type = data.assetType;
  if (data.amount !== undefined) form.buyAmount = data.amount;
  if (data.price !== undefined) form.price = data.price;
}

/** 卖出：数量 + 价格来自 raw；金额由 quantity×price 派生（SellForm 无 amount 字段） */
export function applyErrorPrefillToSell(
  form: SellFormLike,
  data: ErrorRowPrefill
): void {
  applyIdentity(form, data);
  if (data.quantity !== undefined) form.quantity = data.quantity;
  if (data.price !== undefined) form.price = data.price;
}
