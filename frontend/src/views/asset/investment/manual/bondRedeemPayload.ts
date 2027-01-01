import type { Position, PositionCreate } from "@/api/types";

/**
 * 债券兑付的载荷组装（纯函数，可单测）。
 *
 * ## 三条不能动的不变量
 *
 * 1. **金额只取净额**：`net_amount` 原样透传，不做 `price × quantity`。
 *    交割单兑付行的「发生金额」＝面值 + 利息 − 代扣费；照卖出路径用乘法记，
 *    利息会被静默丢掉（用户看到「到账 3168，账面 3120」）。
 * 2. **`avg_price` 恒为 0**：0 是「单价未知，请按净额 ÷ 张数反算」的信号，
 *    由后端 `resolve_redeem_intent` 处理。填一个猜出来的价格会与净额打架，
 *    流水里出现「金额 / 单价 / 数量」三者不自洽。
 * 3. **`fee` 恒为 0**：`net_amount` 已经是扣费后的净额，再减一次是双扣
 *    （`position_bond_command` 文件头「与卖出路径的三处刻意不同」第 2 条）。
 *
 * 抽成纯函数的理由同 `sellFormPayload` / `buyFormPayload`：表单组件只管校验与取值，
 * 口径由这里钉住，回归网直接测这个函数。
 */

/** 兑付请求体：`net_amount` 是 `bond_redeem` 专有字段（后端 `PositionCreate` extra=allow） */
export type BondRedeemKind = "maturity" | "force_redeem" | "put";

export interface BondRedeemBody extends PositionCreate {
  net_amount: number;
  redeem_kind: BondRedeemKind;
}

export interface BondRedeemInput {
  /** 被兑付的持仓（数量、身份键、账户都从它取，不接受外部另传） */
  position: Position;
  /** 账户名（用于流水的 account_name 自愈回填；缺省读持仓上的） */
  ledgerName?: string;
  /** 账户 ID（缺省读持仓上的 ledger_id） */
  ledgerId?: number | null;
  /** 兑付张数 */
  quantity: number;
  /** 到账净额（元） */
  netAmount: number;
  /** 兑付子类型；缺省 maturity（到期兑付） */
  redeemKind?: BondRedeemKind;
  /** 交易日 YYYY-MM-DD */
  tradeDate: string;
  /** 确认日：缺省与交易日同（兑付通常 T+0 到账） */
  confirmDate?: string;
  notes?: string;
}

export function buildBondRedeemPayload(input: BondRedeemInput): BondRedeemBody {
  const { position } = input;
  return {
    op_type: "bond_redeem",
    position_id: position.id,
    symbol: position.symbol,
    name: position.name,
    market: position.market || "CN_A",
    type: position.type,
    ledger_id: input.ledgerId ?? position.ledger_id ?? null,
    account_name: input.ledgerName || position.account_name || "",
    quantity: input.quantity,
    net_amount: input.netAmount,
    redeem_kind: input.redeemKind ?? "maturity",
    avg_price: 0,
    trade_date: input.tradeDate,
    confirm_date: input.confirmDate || input.tradeDate,
    fee: 0,
    currency: position.currency || "CNY",
    notes: input.notes
  };
}

/**
 * 折算单价（元/张）：净额 ÷ 张数。
 *
 * **只用于界面核对**，不进请求体——它和后端反算的单价必须一致，
 * 但真值来源是净额，不是这个派生量。张数或净额非正时返回 `null`（界面显示 `--`）。
 */
export function impliedUnitPrice(
  quantity: number | undefined,
  netAmount: number | undefined
): number | null {
  const qty = quantity || 0;
  const net = netAmount || 0;
  if (qty <= 0 || net <= 0) return null;
  return net / qty;
}
