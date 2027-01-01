import type { Position, PositionCreate } from "@/api/types";

/**
 * 分红 / 红利再投 / 送股拆分 / 红利税补扣的载荷组装（纯函数，可单测）。
 *
 * 抽成纯函数的理由同 `bondRedeemPayload` / `sellFormPayload`：表单组件只管
 * 校验与取值，各模式的字段分叉由这里钉住，回归网直接测这个函数。
 *
 * 「本次变更」预览与落库**共用** `buildDividendBody`：两者若各算一套，分叉时
 * 用户看到 A、记进去是 B，比没有预览更糟。
 */

/** 分红类模式（与后端 `op_type` 同名）；`dividend_tax`（红利税补扣）复用本表单的「选持仓 + 金额」形态 */
export type DividendMode =
  "dividend" | "dividend_reinvest" | "split" | "dividend_tax";

/** 分红表单里随载荷发出去的字段（后端 `PositionCreate` 未声明的走 extra=allow） */
export interface DividendSubmitBody {
  symbol: string;
  name?: string | null;
  op_type: string;
  position_id?: number | null;
  market: string;
  type: string;
  ledger_id?: number | null;
  account_name?: string;
  trade_date: string;
  confirm_date?: string;
  currency?: string;
  fee?: number;
  notes?: string;
  allocation?: null;
  isAfter15?: boolean;
  quantity?: number;
  dividend_amount?: number;
  /** 红利税补扣金额（正数，后端落负值扣税流水，不改持仓份额） */
  amount?: number;
  nav?: number;
}

/** 分红表单模型（`DividendForm.vue` 的 reactive 初值） */
export interface DividendFormModel {
  positionId: number | null;
  dividendAmount?: number;
  nav?: number;
  splitQuantity?: number;
  trade_date: string;
  isAfter15: boolean;
  notes: string;
}

export function createDividendFormDefaults(): DividendFormModel {
  return {
    positionId: null,
    dividendAmount: undefined,
    nav: undefined,
    splitQuantity: undefined,
    trade_date: new Date().toISOString().slice(0, 10),
    isAfter15: false,
    notes: ""
  };
}

export interface DividendPayloadInput {
  /** 模式：决定填哪个字段（quantity / dividend_amount / nav） */
  mode: DividendMode;
  /** 被登记的持仓（身份键、品类、账户都从它取，不接受外部另传） */
  position: Position | null;
  form: DividendFormModel;
  /** 确认日（基金 T+1，取净值链路的估算值）；缺失时回落交易日 */
  confirmDate?: string | null;
  ledgerId?: number | null;
  /** 账户名（流水 account_name 的自愈回填） */
  accountName: string;
}

/**
 * 组装提交载荷。缺持仓或交易日返回 `null`（半成品不该发出去）。
 *
 * 确认日口径：只有基金才有独立的确认日，其余品类当日确认——所以非基金即使
 * `confirmDate` 有值也不采用（那是净值链路给别处算的）。
 */
export function buildDividendBody(
  input: DividendPayloadInput
): DividendSubmitBody | null {
  const { form, mode, position: pos } = input;
  if (!pos || !form.trade_date) return null;

  const isFund = pos.type === "fund";
  const finalConfirmDate =
    isFund && input.confirmDate && input.confirmDate.trim() !== ""
      ? input.confirmDate
      : form.trade_date;

  const body: DividendSubmitBody = {
    symbol: pos.symbol,
    name: pos.name,
    op_type: mode,
    position_id: form.positionId,
    market: pos.market || "CN_A",
    type: pos.type,
    ledger_id: input.ledgerId,
    account_name: input.accountName,
    trade_date: form.trade_date,
    confirm_date: finalConfirmDate,
    currency: pos.currency || "CNY",
    fee: 0,
    notes: form.notes,
    allocation: null,
    isAfter15: form.isAfter15
  };

  if (mode === "split") {
    body.quantity = form.splitQuantity || 0;
  } else if (mode === "dividend_tax") {
    // 补税不是入账：只带正数税额，后端落一笔负值扣税流水（quantity=0，持仓不变）。
    // 字段名用 `amount`（后端 `process_manual_tax` 首选读它，`dividend_amount` 只是兼容别处）。
    body.amount = form.dividendAmount || 0;
  } else if (mode === "dividend") {
    body.dividend_amount = form.dividendAmount || 0;
  } else {
    body.dividend_amount = form.dividendAmount || 0;
    body.nav = form.nav || 0;
    body.quantity =
      form.dividendAmount && form.nav ? form.dividendAmount / form.nav : 0;
  }
  return body;
}

/**
 * 预览用载荷：本模式的必填字段还没填够时返回 `null`。
 *
 * 「本次变更」条据此显示「计算中」，而不是把一份半成品发给后端换一条 400。
 * 校验（持仓是否还存在、数量是否超卖）由预览接口用同一份写路径回答，
 * 这里不写第二套判断。
 */
export function buildDividendPreviewPayload(
  input: DividendPayloadInput
): PositionCreate | null {
  const { form, mode } = input;
  if (mode === "split") {
    if (!form.splitQuantity) return null;
  } else if (!form.dividendAmount) {
    return null;
  } else if (mode === "dividend_reinvest" && !form.nav) {
    return null;
  }
  return buildDividendBody(input) as unknown as PositionCreate | null;
}
