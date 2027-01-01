// src/api/positions.ts
import { http } from "@/utils/http";
import type { AdvisorAdjustGroup } from "./funds";
import type {
  ApiResponse,
  Position,
  PositionCreate,
  PositionGroupedResponse,
  PositionListParams,
  PositionListResponse,
  PositionPreview,
  PositionTransaction,
  PositionUpdate,
  TradeValidationResult
} from "./types";

const BASE_URL = "/api/positions/";

/**
 * 获取持仓分页列表。
 * 对齐后端 list_positions 分页信封：{ data: Position[], total, page, per_page, message }。
 */
export function getPositions(params?: PositionListParams) {
  return http.request<PositionListResponse>("get", BASE_URL, { params });
}

/**
 * 按账户分组获取全部持仓。
 * 对齐后端 group_by=account 返回：{ data: {ledger_id字符串: [position_dict]}, message }。
 * #2372：分组键是 **ledger_id**（String(id)，未归档持仓为 "unfiled"）而非账户名——
 * 账户名是可编辑字段，重名会并组、改名会令按名回查落空；行内仍带 account_name 快照供展示。
 * 独立函数而非给 getPositions 传 { group_by }，保证两条路径的信封类型互不混淆。
 */
export function getPositionsGroupedByAccount() {
  return http.request<PositionGroupedResponse>("get", BASE_URL, {
    params: { group_by: "account" }
  });
}

/** 银行理财结清入参（#3407）：金额为元，gain 可为负（破净产品） */
export interface BankWealthSettleInput {
  settle_date: string;
  /** 回收本金（元）；缺省取当前市值 */
  principal?: number;
  /** 收益（元，可为负）；缺省 0 */
  gain?: number;
}

/** 银行理财结清结果（后端回显差额供用户核对） */
export interface BankWealthSettleResult {
  settled_amount: number;
  gain_amount: number;
  market_value_before: number | null;
  diff_amount: number | null;
  transaction_ids: number[];
  position_id: number;
  ownership_status: string;
}

/** 银行理财结清（POST /api/positions/<id>/settle/，本金与收益分两条流水） */
export function settleBankWealthPosition(
  id: number,
  data: BankWealthSettleInput
) {
  return http.request<ApiResponse<BankWealthSettleResult>>(
    "post",
    `${BASE_URL}${id}/settle/`,
    { data }
  );
}

/** 新增一条持仓记录 */
export function createPosition(data: PositionCreate) {
  // 兜底默认值
  const body = {
    ...data,
    currency: data.currency || "CNY"
  };
  return http.request<ApiResponse<Position>>("post", BASE_URL, {
    data: body,
    headers: { "Content-Type": "application/json" }
  });
}

/**
 * 持仓变更预览（只读，不落库）：记账页「本次变更」条的取数口。
 *
 * 入参与 {@link createPosition} 完全同构 —— 前端把**提交用的那份载荷**原样发来，
 * 不另做一份「预览专用载荷」。少一次转换就少一处口径漂移的机会。
 */
export function previewPosition(data: PositionCreate) {
  const body = {
    ...data,
    currency: data.currency || "CNY"
  };
  return http.request<ApiResponse<PositionPreview>>(
    "post",
    `${BASE_URL}preview/`,
    {
      data: body,
      headers: { "Content-Type": "application/json" }
    }
  );
}

/** 更新一条持仓记录 (PATCH) */
export function updatePosition(id: number, data: PositionUpdate) {
  return http.request<ApiResponse<Position>>("patch", `${BASE_URL}${id}/`, {
    data
  });
}

/** 删除持仓，可选择同时删除关联交易 */
export function deletePosition(
  id: number,
  deleteTransactions: boolean = false
) {
  return http.request<ApiResponse<null>>("delete", `${BASE_URL}${id}/`, {
    params: { delete_transactions: deleteTransactions }
  });
}

/** 获取持仓的关联交易明细 */
export function getPositionTransactions(id: number) {
  return http.request<ApiResponse<PositionTransaction[]>>(
    "get",
    `${BASE_URL}${id}/transactions/`
  );
}

/** 「按流水重算份额」的结果（#3127 补救入口） */
export interface PositionRecomputeResult {
  log_id: number;
  position_id: number;
  symbol: string;
  /** 无流水且无锚点 ⇒ 空壳行被删除（要如实展示，不能只报成功） */
  deleted: boolean;
  /** 份额 / 状态是否真的变了；重复点会得到 false */
  changed: boolean;
  quantity_before: number;
  quantity_after: number;
  avg_price_before: number;
  avg_price_after: number;
  ownership_status_before: string;
  ownership_status_after: string;
}

/**
 * 按该持仓名下的流水重算份额与成本（不可逆，调用前必须让用户确认）。
 *
 * 判据全在后端：份额走锚点派生（快照口径），净额归零是**标记清仓保留行**而不是删行，
 * 无流水且无锚点的空壳行才会被删。审计写 `adjustment_logs`（action=`position_recompute`）。
 */
export function recomputePositionShares(id: number, reason?: string) {
  return http.request<ApiResponse<PositionRecomputeResult>>(
    "post",
    `${BASE_URL}${id}/recompute/`,
    { data: { reason } }
  );
}

/**
 * 投顾组合持仓的主理人上下文（调仓提示，#2740 / D70）。
 *
 * `data` 为 `null` 是**可降级**状态而非错误：组合主数据在 market 域、持仓在 user 域，
 * 本地从未同步过该组合时后端返回 `data=null` + `error_code=0`（不是 500）。
 * 组合元信息与调仓明细由后端复用 `FundService.build_advisor_adjusts` 的既有口径，
 * 前端只做展示。
 *
 * 只接受 `asset_type='portfolio'` 的持仓；传别的持仓 id 后端返回 400。
 */
export interface PositionAdvisorContext {
  position_id: number | null;
  /** 组合平台原生码（`advisor_portfolios.code`） */
  code: string;
  name: string | null;
  /** QIEMAN / DANJUAN / QIANGUNGUN / TIANTIAN / YINGMI */
  platform: string | null;
  /** 按调仓日倒序 */
  adjusts: AdvisorAdjustGroup[];
}

export function getPositionAdvisorContext(id: number, limit = 3) {
  return http.request<ApiResponse<PositionAdvisorContext | null>>(
    "get",
    `${BASE_URL}${id}/advisor-context/`,
    { params: { limit } }
  );
}

/** 按占比批量更新某产品跨账户总价（#1176）的入参 */
export type AllocateValueRequest = {
  /** 产品代码（同一产品跨账户分摊总价） */
  symbol: string;
  /** 产品维度新总价（元），必须 > 0 */
  total_value: number;
  /** 市值录入日期 YYYY-MM-DD，默认今天 */
  as_of?: string;
  /** 限定只分摊到某个账户；缺省覆盖该家庭下全部活跃账户 */
  ledger_id?: number;
};

/** 单个账户的分摊结果 */
export type AllocateValueAllocation = {
  position_id: number;
  ledger_id: number | null;
  allocated_cents: number;
  allocated_yuan: number;
  ratio: number;
};

/** 按占比批量更新总价的返回（后端 value_allocation_service） */
export type AllocateValueResult = {
  symbol: string;
  total_value_cents: number;
  total_weight_cents: number;
  as_of: string;
  allocations: AllocateValueAllocation[];
  /**
   * 上次录入市值之后是否发生过资金进出（申购/赎回/分红）（#1217）。
   * 为 true 时说明「按既有市值占比」这一分摊基数已不能反映实际持有，
   * 需要提示用户在下一个开盘日更新其他存量持仓的总价。
   */
  cash_flow_detected: boolean;
  /** 建议更新其他存量持仓的「下一个开盘日」YYYY-MM-DD；无资金进出时为 null */
  next_trading_day: string | null;
};

/**
 * 产品维度批量更新持仓总价（#1176）。
 *
 * 后端按各账户**既有市值**占比分摊：整数分计算、尾差归占比最大一笔，
 * 保证各账户分配值之和**严格等于**传入总价（不会出现一分钱对不上）。
 * 典型场景：某投顾产品跨两个账户分别投入 2 万 / 3 万，现总价 5.1 万，
 * 直接改总价即可按占比分配为 2.04 万 / 3.06 万。
 */
export function allocateValue(data: AllocateValueRequest) {
  // 注意 BASE_URL 已带尾斜杠，此处不再拼接斜杠，避免 /api/positions//xxx
  return http.request<ApiResponse<AllocateValueResult>>(
    "post",
    `${BASE_URL}allocate-value/`,
    {
      data,
      headers: { "Content-Type": "application/json" }
    }
  );
}

/** 交易规则校验（卖出数量/步长等），后端返回 { valid, message } */
export function validateTradeOrder(data: {
  symbol: string;
  market?: string;
  type: string;
  current_hold: number;
  order_qty: number;
  op_type: "buy" | "sell";
}) {
  return http.request<TradeValidationResult>("post", `${BASE_URL}validate/`, {
    data
  });
}

// ── 基金转换（设计：docs/working-notes/fund-conversion-design-2026-10-17.md） ──

/** 转换试算 / 提交的公共入参 */
export interface ConversionBaseParams {
  /** 账户 ID；缺省取转出持仓所属账户（传入则校验一致） */
  ledger_id?: number | null;
  /** 转出持仓 ID */
  out_position_id: number;
  /** 转出份额（份）；缺省或 <=0 = 全部转出（后端按持仓 4 位精确值） */
  out_quantity?: number | null;
  /** 转入基金代码（6 位裸码） */
  in_symbol: string;
  /** 指定转入金额（元）；缺省 = 净额全部转入。与 in_quantity 二选一 */
  in_amount?: number | null;
  /**
   * 指定转入份额（份，最多 2 位）；与 in_amount 二选一。
   *
   * 为什么需要它：确认单上写的是份额，按金额反算会因 4 位取整差 0.0001，
   * 对账时看着像丢了半份（#2348）。
   */
  in_quantity?: number | null;
  /**
   * 人工修正费用（元）。真实确认单的费用常与费率先算值不一致
   * （基金公司活动、钱包垫资口径），不能只读。
   */
  fee_override?: { redeem?: number | null; compensate?: number | null } | null;
  /** 交易日期 YYYY-MM-DD，缺省今天 */
  trade_date?: string | null;
}

export interface ConversionSubmitParams extends ConversionBaseParams {
  /** 退款去向：money_fund=账户绑定的类现金产品 / account_cash=退回账户现金；有退款时必填 */
  refund_mode?: "money_fund" | "account_cash" | null;
  /** 幂等键（每次提交意图一个 UUID，重发沿用同键） */
  idempotency_key: string;
}

/** 试算结果（金额单位：元；预估份额 2 位展示） */
export interface ConversionEstimateResult {
  out: {
    symbol: string;
    name: string | null;
    quantity: number;
    nav: number;
    amount: number;
    fee: number;
    fee_breakdown: { redeem: number; compensate: number };
    /** 未修正时的算法估算值（人工修正后用于提示「原估算」） */
    fee_estimated?: { redeem: number; compensate: number };
    /** 本次费用是否被人工修正 */
    fee_overridden?: boolean;
    realized_pnl_estimate: number;
  };
  in: {
    symbol: string;
    name: string | null;
    nav: number;
    amount: number;
    quantity: number;
  };
  net_amount: number;
  refund: {
    amount: number;
    options: {
      type: "money_fund" | "account_cash";
      symbol: string | null;
      name: string;
    }[];
  };
  supplement: { amount: number; required: boolean };
  trade_date: string;
  warnings: string[];
}

/** 提交结果（落库后回执） */
export interface ConversionSubmitResult {
  link_group_id: string;
  group_no: string;
  status: string;
  trade_date: string;
  confirm_date: string;
  out: ConversionEstimateResult["out"];
  in: ConversionEstimateResult["in"] & { position_id: number | null };
  refund: { amount: number; mode: string | null; txn_id: number | null };
  warnings: string[];
}

/** 基金转换试算（只读，不落库） */
export function estimateConversion(params: ConversionBaseParams) {
  return http.request<ApiResponse<ConversionEstimateResult>>(
    "post",
    `${BASE_URL}conversion/estimate/`,
    {
      data: params,
      headers: { "Content-Type": "application/json" }
    }
  );
}

/** 基金转换提交（落库：2~3 条流水同 link_group_id） */
export function submitConversion(params: ConversionSubmitParams) {
  return http.request<ApiResponse<ConversionSubmitResult>>(
    "post",
    `${BASE_URL}conversion/`,
    {
      data: params,
      headers: { "Content-Type": "application/json" }
    }
  );
}

// ── 转托管（设计：docs/working-notes/venue-transfer-lof-arbitrage-design-2026-12-04.md）──

/** 转托管提交入参（同一本账内，场外 ⇄ 场内份额迁移） */
export interface VenueTransferParams {
  /** 转出持仓 ID（路径携带；body 一致性校验用，可省略） */
  position_id?: number;
  /** 目标场所 OTC / EXCHANGE（必须与当前场所不同） */
  to_venue: "OTC" | "EXCHANGE";
  /** 迁移份额（份）；缺省或 <=0 = 全部迁移 */
  quantity?: number | null;
  /** 转托管费（元），券商实收；只记在转出腿 */
  fee?: number | null;
  /** 到账日 YYYY-MM-DD，缺省今天；两腿同日 */
  trade_date?: string | null;
  /** 账户 ID；传入则校验与持仓一致（不支持跨账本） */
  ledger_id?: number | null;
  notes?: string | null;
  /** 幂等键（UUID，重复提交 409） */
  idempotency_key: string;
}

/** 转托管提交回执（两腿落库后的组信息） */
export interface VenueTransferResult {
  link_group_id: string;
  group_no: string;
  /** 场所方向，如 OTC->EXCHANGE */
  direction: string;
  quantity: number;
  price: number;
  fee: number;
  from_symbol: string;
  to_symbol: string;
}

/** 转托管提交（落库：同 link_group_id 的 sell + buy 两腿，零现金流、成本平移） */
export function submitVenueTransfer(
  positionId: number,
  params: VenueTransferParams
) {
  return http.request<ApiResponse<VenueTransferResult>>(
    "post",
    `${BASE_URL}${positionId}/transfer/`,
    {
      data: params,
      headers: { "Content-Type": "application/json" }
    }
  );
}

/** 手动可转债转股载荷（M29/P2）：债持仓 + 张数（转股价/正股可由条款带出后覆盖） */
export interface BondConvertPayload {
  position_id: number;
  quantity: number;
  trade_date: string;
  confirm_date?: string;
  target_symbol?: string;
  target_name?: string;
  convert_price?: number;
}

/** 手动可转债转股提交（债腿 withdraw + 股腿 deposit，账面价值结转） */
export function submitBondConvert(data: BondConvertPayload) {
  return http.request<
    ApiResponse<{ id: number; symbol: string; name: string; quantity: number }>
  >("post", `${BASE_URL}bond-convert/`, {
    data,
    headers: { "Content-Type": "application/json" }
  });
}

// ── 待转托管 / 待卖出（派生，不落库；设计 docs/working-notes/lof-arbitrage-entry-flow-2026-12-06.md）──

/** 场外份额可转场内的一条待办（派生结果，不对应任何表） */
export interface PendingTransferItem {
  position_id: number;
  /** 场外裸码，如 161715 */
  symbol: string;
  name: string | null;
  /** 场内形态（SZ161715），仅展示用；提交转托管只需 position_id */
  exchange_symbol: string;
  quantity: number;
  ledger_id: number | null;
  ledger_name: string;
  last_buy_date: string | null;
  /** 预计可转日；已过则为 null（用 transferable_now 表达「现在就转」） */
  estimated_ready_date: string | null;
  transferable_now: boolean;
  /** new_buy = 最近 30 天内买过；exchange_trace = 场内有痕迹的老仓 */
  reason: "new_buy" | "exchange_trace";
}

/** 已转场内、尚未卖出的份额 */
export interface ReadyToSellItem {
  position_id: number;
  symbol: string;
  name: string | null;
  quantity: number;
  ledger_id: number | null;
  ledger_name: string;
  transferred_on: string | null;
  group_no: string | null;
}

export interface TransferTodosResponse {
  pending_transfer: PendingTransferItem[];
  ready_to_sell: ReadyToSellItem[];
  as_of: string;
}

/** 待转托管 / 待卖出（后端实时派生：持仓余额 + 转托管腿 + 证券名录） */
export function getTransferTodos(ledgerId?: number | null) {
  return http.request<ApiResponse<TransferTodosResponse>>(
    "get",
    `${BASE_URL}transfer-todos/`,
    { params: ledgerId ? { ledger_id: ledgerId } : undefined }
  );
}
