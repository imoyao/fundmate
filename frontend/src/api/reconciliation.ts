// src/api/reconciliation.ts
// 统一对账 API（后端 reconciliation/views.py，#1232 P1）
// 信封约定与 positions/summary 一致：业务数据在 data 字段。
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

/** 对账差异项（GET /api/reconciliation/discrepancies/ 元素） */
export interface DiscrepancyItem {
  id: number;
  domain: string;
  ledger_id: number | null;
  symbol: string;
  /** 后端批量解析出的产品名（2026-11-07 第二轮）；为空时前端降级显示代码 */
  display_name?: string | null;
  /**
   * 品种（`positions.type`，名录回退 `fund`；查不到为空串）——2026-11-15。
   *
   * 补录表单靠它决定「能不能按金额 + 当日净值填」：只有场外基金有当日净值；
   * 也让价格输入框按品种取精度档，而不是一律按未知档 4 位兜底。
   */
  asset_type?: string | null;
  discrepancy_type: string; // quantity|cost|cash|orphan
  expected_value: number | null;
  actual_value: number | null;
  diff: number | null;
  status: string; // pending|cleared|ignored
  is_permanent: boolean;
  first_detected_at: string | null;
  updated_at: string | null;
}

/** 对账运行结果（POST /api/reconciliation/run/ 响应 data） */
export interface ReconciliationRunResult {
  run_id: number;
  domain: string;
  data_date: string | null;
  summary: {
    pending?: number;
    cleared?: number;
    ignored?: number;
    orphan?: number;
  };
  created: boolean;
}

/** 对账新鲜度（GET /api/reconciliation/freshness/ 响应 data） */
export interface ReconciliationFreshness {
  /** 数据在上次域 B 对账之后改过（或从未跑过）⇒ 首屏需补跑一次 */
  stale: boolean;
  last_run_at: string | null;
  data_changed_at: string | null;
}

/** 触发一次对账（域 B 默认；域 C 为导入后自动触发） */
export function runReconciliation(
  domain = "B"
): Promise<ApiResponse<ReconciliationRunResult>> {
  return http.post<ApiResponse<ReconciliationRunResult>, unknown>(
    "/api/reconciliation/run/",
    { data: { domain } }
  );
}

/**
 * 域 B 差异是否已过期（数据在上次对账之后改过）。
 *
 * 差异是「算出来落库」的，GET /discrepancies/ 只读 stored 行；不在对账台内发生的写入
 * （导入交割单、别的页面编辑流水）不会自动刷新。首屏据 `stale` 决定是否先跑一次对账，
 * 避免「每次打开都无条件跑」（reconciliation_runs 无清理策略，会线性膨胀）。
 */
export function getReconciliationFreshness(): Promise<
  ApiResponse<ReconciliationFreshness>
> {
  return http.get<ApiResponse<ReconciliationFreshness>, unknown>(
    "/api/reconciliation/freshness/"
  );
}

/** 列出活跃差异（可按域/状态筛） */
export function listDiscrepancies(params?: {
  domain?: string;
  status?: string;
}): Promise<ApiResponse<DiscrepancyItem[]>> {
  return http.get<ApiResponse<DiscrepancyItem[]>, unknown>(
    "/api/reconciliation/discrepancies/",
    { params }
  );
}

/** 忽略一条差异（临时或永久） */
export function ignoreDiscrepancy(
  id: number,
  payload: { permanent?: boolean; reason?: string }
): Promise<ApiResponse<{ id: number; status: string; is_permanent: boolean }>> {
  return http.post<
    ApiResponse<{ id: number; status: string; is_permanent: boolean }>,
    unknown
  >(`/api/reconciliation/discrepancies/${id}/ignore/`, { data: payload });
}

/**
 * 撤销一条差异的忽略（#3872，幂等）。
 *
 * 与「忽略重复组」的撤销同构：语义是「放回待办队列」，位置回到忽略前
 * （`pending`/`cleared`）。差异当前并非 ignored 时后端返回 `restored: false`
 * 且不报错——用户的意图已经达成，前端照此提示即可。
 */
export function undoIgnoreDiscrepancy(
  id: number
): Promise<ApiResponse<{ id: number; status: string; restored: boolean }>> {
  return http.request<
    ApiResponse<{ id: number; status: string; restored: boolean }>
  >("delete", `/api/reconciliation/discrepancies/${id}/ignore/`);
}

/** 就地补充/调整裁决请求（§5.4 / P2） */
export interface AdjustmentPayload {
  /**
   * increment 补一笔流水 / set 用户手填份额成本 / anchor 以持仓现值写锚点（#3125）
   * / recompute 按流水重算份额（#3134）
   *
   * `anchor` 与 `set` 的区别只有一个：份额与成本由**后端从持仓读取**，不由用户手填。
   * 差异行只有份额（`actual_value`）没有成本价，让它代劳要么前端多取一次持仓、
   * 要么用户手抄——后者正是 no_anchor 卡片要避免的事。
   *
   * `recompute` 只传差异编号 + 标的，份额按该持仓名下流水派生；`quantity` 类差异
   * 走 `increment` 是**无效动作**（同时写流水与持仓，差额两端同步移动）。
   */
  kind?: "increment" | "set" | "anchor" | "recompute";
  op_type?: string;
  discrepancy_id?: number;
  reason?: string;
  symbol?: string;
  name?: string;
  asset_type?: string;
  market?: string;
  ledger_id?: number | null;
  account_name?: string;
  quantity?: number;
  avg_price?: number;
  /** 手续费（元）：仅 increment 的 buy/sell 会带；空值不传，后端按 0 计 */
  fee?: number;
  /** 成交日期（YYYY-MM-DD）：补录时与 confirm_date 同值，让流水按真实成交日排序 */
  trade_date?: string;
  confirm_date?: string;
  snapshot_date?: string;
  [key: string]: unknown;
}

/** 就地补充/调整裁决响应 */
export interface AdjustmentResult {
  action: string;
  before: Record<string, unknown>;
  after: Record<string, unknown>;
  log_id: number;
  /** 补录后关联差异的重算结果：status=pending 表示还没平，仍留在队列里继续补 */
  discrepancy?: {
    id: number;
    status: string;
    diff: number | null;
    expected_value: number | null;
    actual_value: number | null;
  };
  /** kind=recompute 的重算明细（份额 / 成本改前改后、是否删行） */
  recompute?: {
    log_id: number;
    position_id: number;
    symbol: string;
    /** 无流水且无锚点 ⇒ 空壳行被物理删除（此时 quantity_after 记 0） */
    deleted: boolean;
    changed: boolean;
    quantity_before: number;
    quantity_after: number;
    avg_price_before: number;
    avg_price_after: number;
    ownership_status_before: string;
    ownership_status_after: string;
  };
}

/**
 * 就地补充/调整（§5.4 / P2）：工作台内直接补录，绝不跳「记一笔」。
 * - increment：补一笔缺失买卖 → process_buy_or_deposit / process_sell_or_withdraw（写流水+持仓）
 * - set：期初建仓 / 直接改数量成本 → upsert_from_holding（SET 语义，不建流水）
 * - recompute：按流水派生结果覆写持仓份额 → recompute_discrepancy_shares（#3134）
 */
export function applyAdjustment(
  payload: AdjustmentPayload
): Promise<ApiResponse<AdjustmentResult>> {
  return http.post<ApiResponse<AdjustmentResult>, unknown>(
    "/api/reconciliation/adjustments/",
    { data: payload }
  );
}

/** 账户持仓快照一致性项（GET /api/reconciliation/ledger-consistency/ 元素，#1133 §4 温柔提醒数据源） */
export interface LedgerConsistencyItem {
  ledger_id: number | null;
  symbol: string;
  name: string | null;
  /** 持仓快照日期（YYYY-MM-DD） */
  snapshot_date: string;
  /** 最近一笔流水日期（YYYY-MM-DD），无流水为 null */
  last_txn_date: string | null;
  /** 截至快照日应有份额（可读单位） */
  expected_qty: number;
  /** 当前实际份额（可读单位） */
  actual_qty: number;
  /** 差额 = 实际 − 应有（可读单位） */
  diff_qty: number;
}

/** 获取账户持仓快照一致性（只读、按需检查；不写 discrepancies 表） */
export function getLedgerConsistency(
  ledgerId?: number
): Promise<ApiResponse<{ items: LedgerConsistencyItem[] }>> {
  return http.get<
    ApiResponse<{ items: LedgerConsistencyItem[] }>,
    { ledger_id?: number }
  >(
    "/api/reconciliation/ledger-consistency/",
    ledgerId != null ? { params: { ledger_id: ledgerId } } : undefined
  );
}

/* ───────────────────────── 域 D：跨账本重复交易（#2151）─────────────────────────
 * 后端 `domains/reconciliation/views.py` 的 ghost-duplicates 系列端点，出参**逐字段照抄**，
 * 不在前端二次推导（与 `api/summary.ts` 的 GhostDuplicateGroup 是同一扫描的两个视角：
 * 那边是 `/api/summary/` 的只读软提示，这里是带 fingerprint 与组内明细的对账入口）。
 */

/** 组内一笔明细（`transactions[]` 元素）——「留一份、删一份」的删除目标 */
export interface GhostDuplicateTxn {
  id: number;
  ledger_id: number;
  ledger_name: string;
  /** 份额（已由后端 Money.min_unit_to_shares 转换） */
  quantity: number;
  /** 单价（已由后端转换） */
  price: number;
  amount_yuan: number;
}

/** 跨账本疑似重复组（GET /api/reconciliation/ghost-duplicates/ 的 groups 元素） */
export interface GhostDuplicateGroupItem {
  /** 稳定 id（sha256(确认日|归一身份|类型|金额|账本集合)），忽略/撤销的定位键 */
  fingerprint: string;
  symbol: string;
  /**
   * 标的展示名（后端取 transactions.position_name，回退 positions.name）；
   * 可能为 null —— null 时前端退回代码，不许臆造名称。
   */
  display_name?: string | null;
  /** 归一身份：同一标的的写法变体（600519 / SH600519）归为一组 */
  symbol_identity: string;
  confirm_date: string | null;
  txn_type: string;
  amount_yuan: number;
  ledger_ids: number[];
  ledger_names: string[];
  count: number;
  /** 组内明细，已按 (ledger_id, id) 升序，与「留一份、删一份」的展示顺序一致 */
  transactions: GhostDuplicateTxn[];
}

/** 域 D 列表响应（GET /api/reconciliation/ghost-duplicates/ 的 data） */
export interface GhostDuplicateList {
  groups: GhostDuplicateGroupItem[];
  /** 当前家庭已忽略的组数（供「已忽略 N 组」入口显示） */
  ignored_count: number;
}

/** 已忽略记录（GET /api/reconciliation/ghost-duplicates/ignored/ 元素，写时快照） */
export interface GhostDuplicateIgnore {
  id: number;
  fingerprint: string;
  /** 以下为忽略当时的快照，可能为 null（快照解析失败时降级） */
  symbol: string | null;
  /**
   * 忽略当时的标的展示名快照（来源同组接口：transactions.position_name，
   * 回退 positions.name）；可能为 null，前端退回代码。
   */
  display_name?: string | null;
  confirm_date: string | null;
  txn_type: string | null;
  amount_yuan: number | null;
  ledger_names: string[];
  reason: string | null;
  ignored_at: string | null;
}

/** 列出跨账本疑似重复组（已减掉忽略项） */
export function listGhostDuplicates(): Promise<
  ApiResponse<GhostDuplicateList>
> {
  return http.get<ApiResponse<GhostDuplicateList>, unknown>(
    "/api/reconciliation/ghost-duplicates/"
  );
}

/** 列出已忽略清单（撤销入口的数据源） */
export function listGhostDuplicateIgnores(): Promise<
  ApiResponse<GhostDuplicateIgnore[]>
> {
  return http.get<ApiResponse<GhostDuplicateIgnore[]>, unknown>(
    "/api/reconciliation/ghost-duplicates/ignored/"
  );
}

/** 忽略一组跨账本重复（幂等：同一指纹重复忽略不报错） */
export function ignoreGhostDuplicate(
  fingerprint: string,
  payload?: { reason?: string }
): Promise<ApiResponse<{ fingerprint: string; id: number }>> {
  return http.post<ApiResponse<{ fingerprint: string; id: number }>, unknown>(
    `/api/reconciliation/ghost-duplicates/${fingerprint}/ignore/`,
    {
      data: payload ?? {}
    }
  );
}

/** 撤销忽略（按记录 id；清单页用，不必让 UI 去拼 64 位指纹） */
export function undoGhostDuplicateIgnoreById(
  ignoreId: number
): Promise<ApiResponse<{ deleted: boolean }>> {
  return http.request<ApiResponse<{ deleted: boolean }>>(
    "delete",
    `/api/reconciliation/ghost-duplicates/ignored/${ignoreId}/`
  );
}

/** 撤销忽略（按指纹；从组列表直接撤销时用） */
export function undoGhostDuplicateIgnore(
  fingerprint: string
): Promise<ApiResponse<{ deleted: boolean }>> {
  return http.request<ApiResponse<{ deleted: boolean }>>(
    "delete",
    `/api/reconciliation/ghost-duplicates/${fingerprint}/ignore/`
  );
}

// ── 域 E：红利税（#541）─────────────────────────────────────────────────────
//
// 这不是「差异」：账内没有两处数字对不上，缺的是账外那笔券商扣税。
// 后端刻意**不自动算税**（税率取决于买入批次持有期，本系统只有聚合持仓），
// 所以这里只列「哪一笔分红还没配到扣税流水 / 扣税金额看着不像红利税」，
// 由用户核对交割单后补记。

/**
 * 域 E 一行的状态。
 *
 * `items` 里只会出现前两种（真待办）；后两种是「系统看过了、但按制度此刻不用处理」
 * 的结论，只走计数（`deferred_count` / `exempt_count`），不进待办、不发提醒。
 *
 * - `待核对`：已卖出、持股 ≤1 年、却没配到扣税流水（漏导入 / 券商未扣）；
 * - `已记-比例异常`：配到了，但金额超过分红的 20%（红利税上限）；
 * - `暂不扣税`：分红日之后还没卖出过——财税〔2015〕101 号规定派息时暂不扣缴；
 * - `依法免税`：已卖出，但持股明显超过 1 年。
 */
export type DividendTaxStatus =
  "待核对" | "已记-比例异常" | "暂不扣税" | "依法免税";

/** 一项红利税待办（后端 `dividend_tax_scan.PendingTaxItem`，粒度 = **一笔分红**） */
export interface DividendTaxPendingItem {
  symbol: string;
  name: string;
  account_name: string;
  /** 分红流水所在的账本 id；抽屉据此显示真实账本名（老后端可能未下发） */
  ledger_id?: number | null;
  /** 分红所属自然年 */
  year: number;
  status: DividendTaxStatus;
  /** 这笔现金分红的金额（分） */
  dividend_cents: number;
  /** 这笔分红的确认/除权日（YYYY-MM-DD） */
  dividend_on: string | null;
  /** 已配到的扣税金额（正数，分）；无税时为 0 */
  tax_cents: number;
  /** 已配到的扣税日（YYYY-MM-DD）；无税时为 null */
  tax_on: string | null;
  /** 已记税占分红的百分比；无税时为 null */
  ratio_pct: number | null;
}

/** `GET /api/reconciliation/dividend-tax/` 的 data 信封 */
export interface DividendTaxPendingData {
  /** 真待办：`待核对` + `已记-比例异常` */
  items: DividendTaxPendingItem[];
  count: number;
  /** 其中「待核对」的条数（比例异常的项不计入） */
  pending_count: number;
  /** 待核对的分红金额合计（分） */
  total_cents: number;
  /** 按制度暂不扣税（未卖出）的笔数 —— 不进待办，只在列表底部折叠说明 */
  deferred_count: number;
  deferred_dividend_cents: number;
  /** 依法免税（已卖出且持股超一年）的笔数 */
  exempt_count: number;
  exempt_dividend_cents: number;
  /** 本次读取顺带写入的站内通知条数（幂等，重复读为 0） */
  reminders_created?: number;
}

// ── #3135 份额被流水反证（reattach 漏网持仓）────────────────────────────────
// 判据与对账收尾报数同源（后端 `position_share_audit`）。单独一个 GET 的理由：工作台要
// 一条**随页面打开就看得见**的线索——只写进 `reconciliation_runs.summary_json` 的话，
// 用户不点「运行对账」就永远看不到，而本卡的痛点正是「界面上无法说明这 1000 从哪来」。

/** 命中持仓名下由「对账补录」写出的流水（成因证据，非普通流水） */
export interface ShareIntegrityAdjustmentTxn {
  id: number;
  txn_type: string;
  /** 份额（份） */
  quantity: number;
  /** 单价（元） */
  price: number;
  /** 成交日 / 确认日（YYYY-MM-DD），两者皆空时为 null */
  trade_date: string | null;
  source: string;
}

/** 后端给出的下一步；`blocked` 为真时前端不得提供一键重算（2026-11-16 起一律如此） */
export interface ShareIntegrityRemedy {
  /**
   * review_adjustment = 先核对/回滚补录流水；
   * verify_flows = 去核对流水，账单确认已清仓则用「改成账单份额」填 0。
   */
  action: "review_adjustment" | "verify_flows";
  hint: string;
  blocked?: boolean;
}

/** 一条「账上还有份额、流水已反证」的持仓 */
export interface ShareIntegrityItem {
  position_id: number;
  symbol: string;
  name: string;
  ledger_id: number | null;
  /** 账户/账本名快照（同产品多持仓时用于区分卡片） */
  account_name: string | null;
  /** 账上份额（份） */
  quantity_now: number;
  /** 按流水派生应得的份额（份） */
  quantity_if_recomputed: number;
  /** 差额 = 派生 − 账上（份），负数即「账上多出来的」 */
  diff: number;
  /** 名下流水净额（份） */
  flow_net: number;
  /**
   * oversold = 净额为负（多半缺买入腿，重算会直接清仓）；
   * netted_out = 净额归零但账上还有份额；
   * oversold_cleared = 账上已清仓、流水仍欠份额（份额被重算钳成 0 后原判据看不见）
   */
  flow_state: "oversold" | "netted_out" | "oversold_cleared";
  /** 对账补录流水；非空时 remedy 一定被改成先核对 */
  adjustment_txns: ShareIntegrityAdjustmentTxn[];
  remedy: ShareIntegrityRemedy;
}

/** `GET /api/reconciliation/share-integrity/` 的 data 信封 */
export interface ShareIntegrityList {
  items: ShareIntegrityItem[];
  total: number;
}

/** 列出「份额被流水反证」的持仓（只读扫描，不写库、不重算） */
export function getShareIntegrity(): Promise<ApiResponse<ShareIntegrityList>> {
  return http.get<ApiResponse<ShareIntegrityList>, unknown>(
    "/api/reconciliation/share-integrity/"
  );
}

/** 列出红利税待办（顺带幂等写站内提醒） */
export function listDividendTaxPending(): Promise<
  ApiResponse<DividendTaxPendingData>
> {
  return http.get<ApiResponse<DividendTaxPendingData>, unknown>(
    "/api/reconciliation/dividend-tax/"
  );
}

/** 确认「这笔分红确实没有税」的身份（与待办项同源，缺一不可） */
export interface DividendTaxAckPayload {
  symbol: string;
  /** 必须回传待办项上的账户名，否则匹配不到（空串代表未归账户） */
  account_name?: string;
  /** 分红日 YYYY-MM-DD */
  dividend_on: string;
  reason?: string;
}

/**
 * 确认「这笔分红确实没有税」，之后不再提醒（幂等）。
 *
 * 为什么不记一笔 0 元扣税：0 元在税法上不是「交了 0 元税」，而是「无需纳税」。
 * 记 0 元流水会虚构一次现金流出，将来真卖出被扣税时还会抢走配对额度。
 */
export function ackDividendTax(payload: DividendTaxAckPayload): Promise<
  ApiResponse<{
    id: number;
    symbol: string;
    account_name: string;
    dividend_on: string | null;
  }>
> {
  return http.post<
    ApiResponse<{
      id: number;
      symbol: string;
      account_name: string;
      dividend_on: string | null;
    }>,
    unknown
  >("/api/reconciliation/dividend-tax/ack/", { data: payload });
}

/** 撤销确认（幂等：本来不存在也返回 `deleted=false`） */
export function revokeDividendTaxAck(
  payload: DividendTaxAckPayload
): Promise<ApiResponse<{ deleted: boolean }>> {
  // 走 POST 子路径而不是 DELETE：项目 http 封装只暴露 get/post，独立路径比给封装
  // 加方法影响面更小（`/ack/` 与 `/ack/revoke/` 在同一个后端函数里按路径分派）。
  return http.post<ApiResponse<{ deleted: boolean }>, unknown>(
    "/api/reconciliation/dividend-tax/ack/revoke/",
    { data: payload }
  );
}

/** 补记一笔红利税（幂等：同标的同一天重复提交返回既有那笔） */
export function recordDividendTax(payload: {
  symbol: string;
  /** 税额（元，正数；后端转分并存为负数） */
  amount: number;
  /** 扣税日 YYYY-MM-DD，缺省今天 */
  tax_on?: string;
  account_name?: string;
}): Promise<
  ApiResponse<{
    id: number;
    symbol: string;
    amount_cents: number;
    confirm_date: string | null;
  }>
> {
  return http.post<
    ApiResponse<{
      id: number;
      symbol: string;
      amount_cents: number;
      confirm_date: string | null;
    }>,
    unknown
  >("/api/reconciliation/dividend-tax/record/", { data: payload });
}

// ── 域 F：悬空引用（#2866）────────────────────────────────────────────────────
// 一组交易流水仍指向已删除的持仓行。后端把修复拆成「列组 → 预览影响 → 回补 → 撤销」
// 四段，字段逐字照抄契约，前端不二次推导、不自造字段。
// 四个函数名统一以 DanglingRef 为前缀，按动作对应四个端点：
//   list… / preview…Reattach / reattach… / undo…Reattach（Reattach 只挂在写操作上，
//   读操作不带，避免 listDanglingRefReattach 这种把读说成写的名字）。

/** 目标持仓候选 / 现存持仓（契约里 live_position 与 candidates 元素同形） */
export interface DanglingRefPosition {
  id: number;
  symbol: string;
  /**
   * 持仓行上的标的名称（`positions.name`）；历史数据可能为空 —— 空时退回代码，
   * 不许臆造。下游用它把下拉 / 标题显示成「名称 · 代码」。
   */
  name?: string | null;
  quantity: number;
  ownership_status: string;
}

/** 组内一笔悬空流水（position_id 指向已不存在的持仓行） */
export interface DanglingRefTransaction {
  id: number;
  txn_type: string;
  trade_date: string | null;
  confirm_date: string | null;
  symbol: string;
  quantity: number;
  amount: number;
  position_id: number;
}

/** 一个待修复分组（GET /api/reconciliation/dangling-refs/ 的 groups 元素） */
export interface DanglingRefGroup {
  key: string;
  /**
   * 组卡唯一键：`key` 是 `ledger|symbol`（核对差异的覆盖判定按它比对），symbol 为空的
   * 组会按标的名拆成多组、`key` 因此可能重复；`group_id` 才是 `:key` / 折叠面板用的唯一键。
   */
  group_id?: string;
  ledger_id: number;
  symbol: string;
  /**
   * 组内流水的标的展示名（后端取 transactions.position_name，回退 positions.name）；
   * 可能为 null —— null 时前端退回代码，不许臆造名称。组内混了多个标的时会写成
   * 「优彩转债 等 114 个标的」，不会再只报第一个名字。
   */
  display_name?: string | null;
  /** 这组流水实际涉及几个标的（按标的名反查 symbol 合并）；>1 时后端判 blocked */
  identity_count?: number;
  txn_count: number;
  dangling_position_ids: number[];
  net_units: number;
  live_position: DanglingRefPosition | null;
  candidates: DanglingRefPosition[];
  /** 错挂组没有「导入批次」语义（它按标的归属聚合，不按导入时间），故可为 null */
  batch_id: number | null;
  batch_label: string;
  flags: string[];
  /** 后端一处判据：缺标的代码 / 无同标的现存持仓行时为 false */
  fixable: boolean;
  /** 不可回补时给出可执行的下一步，前端只显示不自行推导 */
  block_reason: string | null;
  /**
   * 错挂（`position_id` 指向**别的标的**的现存持仓）标记 + 修复方式。
   * 这三个字段只有 `/dangling-refs/mislinked/` 返回的组才有；悬空组为 undefined。
   * 有它 ⇒ 阶段判据由后端给出（`mislink`），不再走「悬空流水下一步」的派生。
   */
  mislinked?: true;
  /** remount=改挂到现存持仓（只改指针）/ rebuild=按流水新建一行再挂回 */
  fix_mode?: "remount" | "rebuild";
  /** 这些流水**现在**挂在哪几条持仓上（错误标的），供用户核对后再确认 */
  wrong_positions?: DanglingRefPosition[];
  /**
   * 无归属流水（`/dangling-refs/unowned/` 返回的组）标记：既无标的归属、
   * 也未挂任何持仓。有它 ⇒ 阶段判据由该标记直接给出（`unowned`），
   * 不走「悬空流水下一步」的派生 —— 补上代码后也不许被派生成 rebuild
   * （rebuild 端点对这类行 400：没有指针可修、没有持仓可挂）。
   */
  unowned?: true;
  transactions: DanglingRefTransaction[];
}

/** 批次（GET /api/reconciliation/dangling-refs/ 的 batches 元素） */
export interface DanglingRefBatch {
  id: number;
  label: string;
  txn_count: number;
  ledger_ids: number[];
  symbol_count: number;
}

/** 域 F 列表响应（GET /api/reconciliation/dangling-refs/ 的 data） */
export interface DanglingRefList {
  total: number;
  group_count: number;
  batch_count: number;
  /** 缺标的 / 缺交易日期的流水条数 */
  null_symbol: number;
  null_trade_date: number;
  /** 可直接回补的流水条数（≠ total，其余需先补全数据） */
  fixable_count: number;
  groups: DanglingRefGroup[];
  batches: DanglingRefBatch[];
}

/** 预览影响（GET /api/reconciliation/dangling-refs/preview/ 的 data） */
export interface DanglingRefPreview {
  txn_count: number;
  target_position: DanglingRefPosition | null;
  quantity_before: number;
  quantity_if_recomputed: number;
  delta: number;
  safe: boolean;
  warnings: string[];
}

/** 回补后「份额 vs 按流水派生」的一致性差异（后端只读派生，不动份额） */
export interface DanglingRefShareCheck {
  /** 当前持仓份额（本次回补没有改动它） */
  quantity_now: number;
  /** 若此刻按流水重算应得的份额（含快照锚点的同一派生入口） */
  quantity_if_recomputed: number;
  /** 上面两者之差（expected − now）；负数＝持仓多于流水，即「卖完了还留着份额」 */
  diff: number;
  /** 差异超阈值时为真：份额与流水已不自洽，需用户决定是否重算 */
  recompute_suggested: boolean;
  /** 给用户看的中文说明，无差异时为 null */
  hint: string | null;
}

/** 回补结果（POST /api/reconciliation/dangling-refs/reattach/ 的 data） */
export interface DanglingRefReattachResult {
  log_id: number;
  updated: number;
  /** 本次是否真的执行了份额重算（#3384）；false 时 quantity_after === quantity_before */
  recompute: boolean;
  /** 随行重算的审计日志编号；撤销时凭它成对回退份额 */
  recompute_log_id: number | null;
  /** 用户要求了重算但该持仓不满足条件时的原因：cleared / no_quantity / refused */
  recompute_skipped: string | null;
  quantity_before: number;
  quantity_after: number;
  /** #3127：挂回只改归属，份额可能因此与流水不自洽，必须当场回报 */
  share_check: DanglingRefShareCheck;
}

/** 撤销结果（POST /api/reconciliation/dangling-refs/undo/ 的 data） */
export interface DanglingRefUndoResult {
  restored: number;
  log_id: number;
}

/** 列出悬空引用分组、批次与汇总（只读扫描，不写库） */
export function listDanglingRefs(): Promise<ApiResponse<DanglingRefList>> {
  return http.get<ApiResponse<DanglingRefList>, unknown>(
    "/api/reconciliation/dangling-refs/"
  );
}

/** 预览把这一批流水挂到目标持仓后的份额变化（提交前必须先展示） */
export function previewDanglingRefReattach(params: {
  transaction_ids: number[];
  target_position_id: number;
}): Promise<ApiResponse<DanglingRefPreview>> {
  return http.get<
    ApiResponse<DanglingRefPreview>,
    { transaction_ids: string; target_position_id: number }
  >("/api/reconciliation/dangling-refs/preview/", {
    params: {
      transaction_ids: params.transaction_ids.join(","),
      target_position_id: params.target_position_id
    }
  });
}

/** 二次回补：把选定流水指向目标持仓（写操作，成功后凭 log_id 撤销） */
export function reattachDanglingRefs(payload: {
  transaction_ids: number[];
  target_position_id: number;
  reason?: string;
  /**
   * #3384：为 true 时在同一事务里按流水重算份额（带「不许把有份额的持仓算到 0」闸门），
   * 失败则整批 400、一个字节都不写。默认 false 仅为兼容旧调用，UI 一律显式传。
   */
  recompute?: boolean;
}): Promise<ApiResponse<DanglingRefReattachResult>> {
  return http.post<ApiResponse<DanglingRefReattachResult>, unknown>(
    "/api/reconciliation/dangling-refs/reattach/",
    { data: payload }
  );
}

/** 撤销一次回补（按 log_id 还原，成功后列表由调用方重拉） */
export function undoDanglingRefReattach(
  logId: number
): Promise<ApiResponse<DanglingRefUndoResult>> {
  return http.post<ApiResponse<DanglingRefUndoResult>, unknown>(
    "/api/reconciliation/dangling-refs/undo/",
    { data: { log_id: logId } }
  );
}

// ── 域 F 第三条写路径：按流水重建持仓 ─────────────────────────────────────────
// 适用场景：持仓行被旧版「整笔卖出删行」物理删除，而买入流水还在（position_id 指向
// 已不存在的行）。既有的「回补关联」只认**现存**候选持仓，「补全信息」只改 symbol /
// trade_date，都救不了这类数据 —— 于是补录卖出会报「找不到这笔持仓」。
// 本组端点以流水为真相源建那一行：份额与成本由流水派生，不是用户手填。

/** 重建前预览（GET /api/reconciliation/dangling-refs/rebuild-preview/ 的 data） */
export interface DanglingRefRebuildPreview {
  txn_count: number;
  /** 组内唯一标的；多标的会被后端判为不可重建 */
  symbol: string | null;
  /** 标的名称（来源 transactions.position_name）；标题用它，代码只作事实行 */
  display_name: string | null;
  ledger_id: number | null;
  ledger_name: string | null;
  asset_type: string | null;
  /** 组内最早 / 最晚生效日（YYYY-MM-DD），用于让用户对照账单确认范围 */
  first_date: string | null;
  last_date: string | null;
  /** 派生出的净份额（份）与成本均价（元）——用户不必自己算 */
  net_units: number;
  avg_price: number;
  /** 后端一处判据：缺代码 / 跨账本 / 已有同标的持仓行 / 净额 ≤ 0 时为 false */
  rebuildable: boolean;
  /** 不可重建时给出可执行的下一步，前端只显示不自行推导 */
  block_reason: string | null;
  /** 口径与已知边界（不是「还原历史」，是按这组流水派生），必须原样展示 */
  warnings: string[];
}

/** 重建结果（POST /api/reconciliation/dangling-refs/rebuild/ 的 data） */
export interface DanglingRefRebuildResult {
  log_id: number;
  position_id: number;
  symbol: string;
  display_name: string | null;
  quantity: number;
  avg_price: number;
  txn_count: number;
}

/** 撤销重建结果（POST /api/reconciliation/dangling-refs/rebuild-undo/ 的 data） */
export interface DanglingRefRebuildUndoResult {
  restored: number;
  /** 1 = 期间被动过（已补卖出等），本次不撤销；数据不变但留痕 */
  skipped: number;
  log_id: number;
  skip_reason: string | null;
}

/** 预览按流水重建持仓会得到什么（只读，提交前必须先展示） */
export function previewDanglingRefRebuild(
  transactionIds: number[]
): Promise<ApiResponse<DanglingRefRebuildPreview>> {
  return http.get<
    ApiResponse<DanglingRefRebuildPreview>,
    { transaction_ids: string }
  >("/api/reconciliation/dangling-refs/rebuild-preview/", {
    params: { transaction_ids: transactionIds.join(",") }
  });
}

/** 按流水重建持仓并把这一组流水挂回去（写操作，成功后凭 log_id 撤销） */
export function rebuildDanglingRefPosition(payload: {
  transaction_ids: number[];
  reason?: string;
  /** 后端硬校验 `is True`：二次确认后才允许写入 */
  confirm: boolean;
}): Promise<ApiResponse<DanglingRefRebuildResult>> {
  return http.post<ApiResponse<DanglingRefRebuildResult>, unknown>(
    "/api/reconciliation/dangling-refs/rebuild/",
    { data: payload }
  );
}

/** 撤销一次重建（流水回到悬空、新持仓删除；期间被动过则 skipped=1 并给原因） */
export function undoDanglingRefRebuild(
  logId: number
): Promise<ApiResponse<DanglingRefRebuildUndoResult>> {
  return http.post<ApiResponse<DanglingRefRebuildUndoResult>, unknown>(
    "/api/reconciliation/dangling-refs/rebuild-undo/",
    { data: { log_id: logId } }
  );
}

// ── 域 F 重建的批量档：一次请求处理多组 ─────────────────────────────────────
// 真库 rebuild 阶段实测 90 组（2026-11-14），逐组「预览 + 写入」= 180 次往返，而组与组
// 之间用户没有任何决策点。批量**不新增写路径**：后端仍逐组跑同一份 plan、每组一条审计
// 日志，只是把往返压成 2 次（预览一次、写入一次）。业务上不可重建的组会被跳过并回报原因。

/** 批量预览里的一组（单组预览 + 组内流水 id + 账本名） */
export interface DanglingRefBatchPreviewGroup extends DanglingRefRebuildPreview {
  /** 这一组的流水 id，原样回传给写入端点 */
  transaction_ids: number[];
}

/** 批量预览（GET /api/reconciliation/dangling-refs/rebuild-batch-preview/ 的 data） */
export interface DanglingRefBatchPreview {
  group_count: number;
  rebuildable_count: number;
  blocked_count: number;
  /** 只统计可重建组的流水条数，与「将重建 N 组」同一范围 */
  txn_count: number;
  groups: DanglingRefBatchPreviewGroup[];
}

/** 批量重建结果（POST /api/reconciliation/dangling-refs/rebuild-batch/ 的 data） */
export interface DanglingRefBatchRebuildResult {
  rebuilt: Array<DanglingRefRebuildResult & { transaction_ids: number[] }>;
  /** 业务上不可重建的组：跳过并给后端原话原因，不静默 */
  skipped: Array<{
    transaction_ids: number[];
    symbol: string | null;
    reason: string;
  }>;
  log_ids: number[];
}

/** 批量撤销结果（POST /api/reconciliation/dangling-refs/rebuild-batch-undo/ 的 data） */
export interface DanglingRefBatchUndoResult {
  results: DanglingRefRebuildUndoResult[];
  restored: number;
  skipped: number;
}

/** 枚举全部悬空组并逐组给出将建出的持仓（只读，无参数） */
export function previewDanglingRefRebuildBatch(): Promise<
  ApiResponse<DanglingRefBatchPreview>
> {
  return http.get<ApiResponse<DanglingRefBatchPreview>, unknown>(
    "/api/reconciliation/dangling-refs/rebuild-batch-preview/"
  );
}

/** 批量按流水重建持仓（写操作；`confirm` 必须是 `true`，后端硬校验） */
export function rebuildDanglingRefPositionBatch(payload: {
  groups: number[][];
  reason?: string;
  confirm: boolean;
}): Promise<ApiResponse<DanglingRefBatchRebuildResult>> {
  return http.post<ApiResponse<DanglingRefBatchRebuildResult>, unknown>(
    "/api/reconciliation/dangling-refs/rebuild-batch/",
    { data: payload }
  );
}

/** 批量撤销重建：逐条回滚，期间被改过的那条 skipped=1 并给原因，不影响其余 */
export function undoDanglingRefRebuildBatch(
  logIds: number[]
): Promise<ApiResponse<DanglingRefBatchUndoResult>> {
  return http.post<ApiResponse<DanglingRefBatchUndoResult>, unknown>(
    "/api/reconciliation/dangling-refs/rebuild-batch-undo/",
    { data: { log_ids: logIds } }
  );
}

// ── 域 F 第四类：挂错标的（position_id 指向别的标的的现存持仓）──────────────────
// 既有的「回补关联」与「按流水重建持仓」都要求 position_id **悬空**（持仓行不存在），
// 而这里持仓**存在**、只是标的对不上 —— 两条修法都拒绝，数据既看不见也修不了。
// 后端检出比的是归一后的**证券代码**（不含交易场所），修法只有一条：
// 同账本有同标的持仓 ⇒ 只改指针；没有 ⇒ 按这组流水新建一行再挂回。

/** 错挂分组的列表（GET /api/reconciliation/dangling-refs/mislinked/ 的 data） */
export interface MislinkedRefList {
  total: number;
  group_count: number;
  fixable_count: number;
  /** 形状与 DanglingRefGroup 兼容，另有 mislinked / fix_mode / wrong_positions */
  groups: DanglingRefGroup[];
}

/** 改挂前预览（GET /api/reconciliation/dangling-refs/mislink-preview/ 的 data） */
export interface MislinkedRefPreview {
  txn_count: number;
  symbol: string | null;
  display_name: string | null;
  ledger_id: number | null;
  asset_type: string | null;
  /** remount=只改指针 / rebuild=按流水新建一行 */
  mode: "remount" | "rebuild";
  /** 将改挂到的持仓；null 表示会按流水新建一行 */
  target_position: DanglingRefPosition | null;
  /** 这几笔流水**现在**挂在哪几条持仓上（错误标的） */
  wrong_position_ids: number[];
  net_units: number;
  avg_price: number;
  fixable: boolean;
  block_reason: string | null;
  /** 口径与已知边界（尤其是「错误持仓份额不会自动重算」），必须原样展示 */
  warnings: string[];
}

/** 改挂结果（POST /api/reconciliation/dangling-refs/mislink/ 的 data） */
export interface MislinkedRefFixResult {
  log_id: number;
  mode: "remount" | "rebuild";
  position_id: number;
  /** 本次新建的持仓 id；remount 模式为 null */
  created_position_id: number | null;
  symbol: string;
  display_name: string | null;
  quantity: number;
  avg_price: number;
  txn_count: number;
}

/** 撤销改挂结果（POST /api/reconciliation/dangling-refs/mislink-undo/ 的 data） */
export interface MislinkedRefUndoResult {
  restored: number;
  skipped: number;
  log_id: number;
  skip_reason: string | null;
}

/** 列出「挂错标的」的流水分组（只读扫描，不写库） */
export function listMislinkedRefs(): Promise<ApiResponse<MislinkedRefList>> {
  return http.get<ApiResponse<MislinkedRefList>, unknown>(
    "/api/reconciliation/dangling-refs/mislinked/"
  );
}

/** 预览把这一批流水改挂到正确标的后会落到哪条持仓（只读） */
export function previewMislinkedRefFix(
  transactionIds: number[]
): Promise<ApiResponse<MislinkedRefPreview>> {
  return http.get<
    ApiResponse<MislinkedRefPreview>,
    { transaction_ids: string }
  >("/api/reconciliation/dangling-refs/mislink-preview/", {
    params: { transaction_ids: transactionIds.join(",") }
  });
}

/** 把一批挂错标的的流水改挂到正确标的（写操作，成功后凭 log_id 撤销） */
export function fixMislinkedRefs(payload: {
  transaction_ids: number[];
  reason?: string;
  /** 后端硬校验 `is True`：二次确认后才允许写入 */
  confirm: boolean;
}): Promise<ApiResponse<MislinkedRefFixResult>> {
  return http.post<ApiResponse<MislinkedRefFixResult>, unknown>(
    "/api/reconciliation/dangling-refs/mislink/",
    { data: payload }
  );
}

/** 撤销一次改挂（流水放回原持仓；本次新建的持仓删掉，期间被动过则 skipped=1） */
export function undoMislinkedRefFix(
  logId: number
): Promise<ApiResponse<MislinkedRefUndoResult>> {
  return http.post<ApiResponse<MislinkedRefUndoResult>, unknown>(
    "/api/reconciliation/dangling-refs/mislink-undo/",
    { data: { log_id: logId } }
  );
}

// ── 域 F 第五类：无归属流水（#3126）──────────────────────────────────────────
// 这些流水既没有标的代码归属、也没挂到任何持仓上：不进任何持仓视图，全库扫描
// 之外一处都看不见。修法按组判定（`unownedOutcome`，其余端点仍不适用）：
// - 补全标的（enrich）；
// - 同账本唯一候选 → 核对并挂回 + 受闸门重算（/unowned/preview|reattach）；
// - 按流水重建持仓（rebuild）——仅当字段齐、净额 > 0 且同账本无同标的持仓；
// - 显式删除（净额 ≤ 0 或同账本有多条同标的持仓时只剩这一条）。
// reattach / mislink 的通用端点仍一律 400（position_id 为空）；唯一候选走专用端点。
// 组形状与悬空组兼容，额外只有 unowned 标记；fixable 恒 false、live_position 为 null，
// candidates 仅在唯一候选时给出 —— 前端照抄，不二次推导归属。

/** 无归属分组（GET /api/reconciliation/dangling-refs/unowned/ 的 groups 元素） */
export interface UnownedRefGroup extends DanglingRefGroup {
  unowned: true;
}

/** 无归属列表响应（GET /api/reconciliation/dangling-refs/unowned/ 的 data） */
export interface UnownedRefList {
  total: number;
  group_count: number;
  batch_count: number;
  null_symbol: number;
  null_trade_date: number;
  /** 恒为 0：这类组没有可挂回的持仓指针，「可直接回补」口径不适用 */
  fixable_count: number;
  groups: UnownedRefGroup[];
  batches: DanglingRefBatch[];
}

/** 列出无归属流水的分组与批次（只读扫描，不写库） */
export function listUnownedRefs(): Promise<ApiResponse<UnownedRefList>> {
  return http.get<ApiResponse<UnownedRefList>, unknown>(
    "/api/reconciliation/dangling-refs/unowned/"
  );
}

/** 无归属组核对预览（只读）：形状与域 F 的 preview 一致，目标由后端现算并校验 */
export function previewUnownedReattach(params: {
  transaction_ids: number[];
  target_position_id: number;
}): Promise<ApiResponse<DanglingRefPreview>> {
  return http.get<
    ApiResponse<DanglingRefPreview>,
    { transaction_ids: string; target_position_id: number }
  >("/api/reconciliation/dangling-refs/unowned/preview/", {
    params: {
      transaction_ids: params.transaction_ids.join(","),
      target_position_id: params.target_position_id
    }
  });
}

/** 核对后挂回唯一候选持仓：同一事务清 orphan 标记、按流水重算并写审计 */
export function reattachUnowned(payload: {
  transaction_ids: number[];
  target_position_id: number;
  reason?: string;
}): Promise<ApiResponse<DanglingRefReattachResult>> {
  return http.post<ApiResponse<DanglingRefReattachResult>, unknown>(
    "/api/reconciliation/dangling-refs/unowned/reattach/",
    { data: payload }
  );
}

// ── 无归属组第 5 个出口：建清仓持仓并挂回（净额 ≤ 0）───────────────────────
// 为什么不是删除：这类组（买入腿来自只带金额的旧导入、卖出腿齐全）是**有成本凭据的
// 历史交易**；真库既有的清仓转债标准形态就是「0 份额持仓 + 全部流水挂其名下」。
// 后端补的就是这个形态：只新建承接口，不改任何既有持仓份额。
//
// `sibling_count` 是同账本同标的的**零份额**流水数：`unowned_condition` 刻意排除
// `quantity = 0`（避免百来条货基/分红噪声），所以那批买入在清单里看不见，
// 但会随组一起挂回 —— 成本凭据正是它们。

/** 建清仓持仓的只读预演（GET .../settle-cleared/preview/ 的 data） */
export interface SettleClearedPreview {
  settleable: boolean;
  block_reason: string | null;
  transaction_ids: number[];
  /** 组内流水条数（清单里能看见的那部分） */
  txn_count: number;
  net_units: number;
  ledger_id: number | null;
  ledger_name: string | null;
  symbol: string | null;
  name: string | null;
  /** 清仓日 = 组内最后一条流水的归属日（与锚点同日） */
  cleared_at: string | null;
  anchor_date: string | null;
  avg_price: number;
  /** 买入腿缺份额 ⇒ 成本未知（后端不拿金额反推张数） */
  avg_price_unknown: boolean;
  sibling_ids: number[];
  sibling_count: number;
  /** 实际会挂回的条数 = txn_count + sibling_count */
  attach_count: number;
}

/** 补建已清仓持仓的写入结果 */
export interface SettleClearedResult {
  position_id: number;
  log_id: number;
  ledger_id: number | null;
  ledger_name: string | null;
  symbol: string | null;
  name: string | null;
  /** 实际挂回条数（含零份额兄弟流水） */
  txn_count: number;
  group_txn_count: number;
  sibling_count: number;
  net_units: number;
  avg_price: number;
  avg_price_unknown: boolean;
  cleared_at: string;
}

/** 最近补建的一条已清仓持仓（GET .../settle-cleared/history/ 的 items 元素） */
export interface SettleClearedHistoryItem {
  log_id: number;
  position_id: number;
  ledger_id: number | null;
  ledger_name: string | null;
  symbol: string | null;
  name: string | null;
  txn_count: number;
  cleared_at: string | null;
  created_at: string | null;
  reason: string | null;
  undoable: boolean;
  undo_block_reason: string | null;
}

/** 只读预演：这组能不能建清仓持仓、锚点落在哪天、会承接几条 */
export function previewSettleCleared(
  transactionIds: number[]
): Promise<ApiResponse<SettleClearedPreview>> {
  return http.get<ApiResponse<SettleClearedPreview>, unknown>(
    "/api/reconciliation/dangling-refs/unowned/settle-cleared/preview/",
    { params: { transaction_ids: transactionIds.join(",") } }
  );
}

/** 建清仓持仓并挂回整组（写操作，凭 log_id 可撤销） */
export function settleClearedUnowned(payload: {
  transaction_ids: number[];
  reason?: string;
}): Promise<ApiResponse<SettleClearedResult>> {
  return http.post<ApiResponse<SettleClearedResult>, unknown>(
    "/api/reconciliation/dangling-refs/unowned/settle-cleared/",
    { data: payload }
  );
}

/** 最近补建的已清仓持仓（只读；关闭结果弹窗后仍可找回并撤销） */
export function listSettleClearedHistory(
  limit = 20
): Promise<ApiResponse<{ items: SettleClearedHistoryItem[] }>> {
  return http.get<ApiResponse<{ items: SettleClearedHistoryItem[] }>, unknown>(
    "/api/reconciliation/dangling-refs/unowned/settle-cleared/history/",
    { params: { limit } }
  );
}

/** 撤销一次补建已清仓持仓（流水回原位，持仓行删除；期间动过则整体拒绝） */
export function undoSettleCleared(
  logId: number
): Promise<
  ApiResponse<{ log_id: number; deleted_position_id: number; restored: number }>
> {
  return http.post<
    ApiResponse<{
      log_id: number;
      deleted_position_id: number;
      restored: number;
    }>,
    unknown
  >("/api/reconciliation/dangling-refs/unowned/settle-cleared/undo/", {
    data: { log_id: logId }
  });
}

// ── 无归属组的批量档：一次把多组「补建已清仓持仓」───────────────────────────
// 与批量重建同一模式：后端逐组跑同一份 plan、每组一条审计日志；不符合条件的组
// 进 skipped 并带原话原因，不静默、不硬建。

/** 批量预览里的一组（单组预览 + 账本名） */
export interface SettleClearedBatchPreviewGroup extends SettleClearedPreview {
  ledger_name: string | null;
}

/** 批量「记为已清仓」预览（GET .../settle-cleared-batch-preview/ 的 data） */
export interface SettleClearedBatchPreview {
  group_count: number;
  settleable_count: number;
  blocked_count: number;
  /** 可处理组里清单可见的流水条数 */
  txn_count: number;
  /** 可处理组实际会挂回的条数（含组外零份额流水） */
  attach_count: number;
  groups: SettleClearedBatchPreviewGroup[];
}

/** 批量「记为已清仓」结果 */
export interface SettleClearedBatchResult {
  settled: Array<SettleClearedResult & { transaction_ids: number[] }>;
  skipped: Array<{
    transaction_ids: number[];
    symbol: string | null;
    reason: string;
  }>;
  log_ids: number[];
}

/** 批量撤销「记为已清仓」结果 */
export interface SettleClearedBatchUndoResult {
  results: Array<{
    log_id: number;
    deleted_position_id: number | null;
    restored: number;
    skipped: number;
    skip_reason: string | null;
  }>;
  restored: number;
  skipped: number;
}

/** 枚举全部无归属组并逐组给出能否记为已清仓（只读，无参数） */
export function previewSettleClearedBatch(): Promise<
  ApiResponse<SettleClearedBatchPreview>
> {
  return http.get<ApiResponse<SettleClearedBatchPreview>, unknown>(
    "/api/reconciliation/dangling-refs/unowned/settle-cleared-batch-preview/"
  );
}

/** 批量记为已清仓（写操作；`confirm` 必须是 `true`，后端硬校验） */
export function settleClearedUnownedBatch(payload: {
  groups: number[][];
  reason?: string;
  confirm: boolean;
}): Promise<ApiResponse<SettleClearedBatchResult>> {
  return http.post<ApiResponse<SettleClearedBatchResult>, unknown>(
    "/api/reconciliation/dangling-refs/unowned/settle-cleared-batch/",
    { data: payload }
  );
}

/** 批量撤销「记为已清仓」：逐条回滚，期间被动过的那条 skipped=1 并给原因 */
export function undoSettleClearedBatch(
  logIds: number[]
): Promise<ApiResponse<SettleClearedBatchUndoResult>> {
  return http.post<ApiResponse<SettleClearedBatchUndoResult>, unknown>(
    "/api/reconciliation/dangling-refs/unowned/settle-cleared-batch-undo/",
    { data: { log_ids: logIds } }
  );
}

// ── 域 G：缺账本孤儿流水（#2875）─────────────────────────────────────────────
// 这些流水 ledger_id / position_id 都是 NULL：不进任何账本视图，只能全表扫描发现。
// 后端只在「同 family 下按 account_name 精确同名且唯一」时才允许回填，**只改
// ledger_id 一列**、不动份额与其它列；字段逐字照抄契约，前端不二次推导归属。
// 与域 F 的区别：域 F 需要用户选目标持仓并预览份额影响；域 G 的归属由后端
// 唯一判定，前端负责把「每条流水 → 哪个账本」逐条摊开给用户看，再二次确认。

/** 组内一条缺账本流水（GET /api/reconciliation/orphan-ledger/ 的 transactions 元素） */
export interface OrphanLedgerTransaction {
  id: number;
  txn_type: string;
  trade_date: string | null;
  confirm_date: string | null;
  symbol: string | null;
  /**
   * 流水标的展示名（后端取 transactions.position_name，回退 positions.name）；
   * 可能为 null，前端退回代码。
   */
  display_name?: string | null;
  asset_type: string | null;
  /** 账户名快照：归属判定唯一的输入 */
  account_name: string | null;
  /** 金额（元，后端已 /100）；quantity 不在响应里，本接口不碰份额 */
  amount: number;
  created_at: string | null;
  /** 后端解析出的目标账本 id；null = 无法唯一归属 */
  resolved_ledger_id: number | null;
  /** 无法归属的具体原因；可归属时为 null */
  block_reason: string | null;
}

/** 归属账本摘要 */
export interface OrphanLedgerTarget {
  id: number;
  name: string | null;
}

/** 一个归属分组（可回填组 key 为 `ledger:{id}`；不可归属的固定为 `blocked`） */
export interface OrphanLedgerGroup {
  key: string;
  resolved_ledger: OrphanLedgerTarget | null;
  txn_count: number;
  /** 组级原因：组内原因不一致时是概括说明，逐条真实原因看 transactions */
  block_reason: string | null;
  batch_id: number;
  batch_label: string;
  transactions: OrphanLedgerTransaction[];
}

/** 导入批次（按 created_at 相邻间隔 > 600 秒切分） */
export interface OrphanLedgerBatch {
  id: number;
  label: string;
  txn_count: number;
}

/** 域 G 列表响应（GET /api/reconciliation/orphan-ledger/ 的 data） */
export interface OrphanLedgerList {
  total: number;
  /** 可唯一归属、可回填的流水条数 */
  fixable_count: number;
  blocked_count: number;
  batch_count: number;
  groups: OrphanLedgerGroup[];
  batches: OrphanLedgerBatch[];
}

/** 回填结果（POST /api/reconciliation/orphan-ledger/backfill/ 的 data） */
export interface OrphanLedgerBackfillResult {
  log_id: number;
  updated: number;
  ledgers: Array<{ id: number; name: string | null; count: number }>;
}

/** 撤销结果（POST /api/reconciliation/orphan-ledger/undo/ 的 data） */
export interface OrphanLedgerUndoResult {
  restored: number;
  log_id: number;
}

/** 列出缺账本孤儿流水的分组与批次（只读扫描，不写库） */
export function listOrphanLedgers(): Promise<ApiResponse<OrphanLedgerList>> {
  return http.get<ApiResponse<OrphanLedgerList>, unknown>(
    "/api/reconciliation/orphan-ledger/"
  );
}

/** 按用户显式给出的流水 id 回填账本（写操作，成功后凭 log_id 撤销） */
export function backfillOrphanLedgers(payload: {
  transaction_ids: number[];
  reason?: string;
}): Promise<ApiResponse<OrphanLedgerBackfillResult>> {
  return http.post<ApiResponse<OrphanLedgerBackfillResult>, unknown>(
    "/api/reconciliation/orphan-ledger/backfill/",
    { data: payload }
  );
}

/** 撤销一次回填（按 log_id 还原，成功后列表由调用方重拉） */
export function undoOrphanLedgerBackfill(
  logId: number
): Promise<ApiResponse<OrphanLedgerUndoResult>> {
  return http.post<ApiResponse<OrphanLedgerUndoResult>, unknown>(
    "/api/reconciliation/orphan-ledger/undo/",
    { data: { log_id: logId } }
  );
}

// ── 域 F 续：数据缺失流水的「补全信息 / 显式删除」（#2866）──────────────────
// 532 条 blocked 数据在 #2926 里只能看、不能动。这两条写路径都要求用户显式动作：
// 补全只填空值（symbol / trade_date），删除要求输入「删除」二字二次确认。
// 后端在写入前会再次校验「仍悬空 + 同一 family」，并写 adjustment_logs 供撤销。
// ⚠️ 路径必须带 /api 前缀：src/api/__tests__/reconciliationApiPrefix.spec.ts 会读源码
// 钉死这一点（Vite 只代理 /api，漏前缀会拿到 index.html，页面静默显示全 0）。

/** 补全前预览（GET /enrich-preview/ 的 data） */
export interface DanglingRefEnrichPreview {
  txn_count: number;
  fill_symbol_count: number;
  fill_date_count: number;
  unchanged_count: number;
  symbol: string | null;
  trade_date: string | null;
  candidate_positions: Array<{
    id: number;
    symbol: string;
    ledger_id: number;
    quantity: number;
    ownership_status: string;
  }>;
  changes: Array<{
    id: number;
    symbol_before: string | null;
    symbol_after: string | null;
    trade_date_before: string | null;
    trade_date_after: string | null;
    asset_type: string | null;
  }>;
  warnings: string[];
}

/** 补全结果（POST /enrich/ 的 data） */
export interface DanglingRefEnrichResult {
  log_id: number;
  updated: number;
  skipped: number;
  symbol: string | null;
  trade_date: string | null;
}

/** 删除前预览（GET /delete-preview/ 的 data），数量是「份」、金额是「元」 */
export interface DanglingRefDeletePreview {
  txn_count: number;
  transactions: Array<{
    id: number;
    txn_type: string;
    trade_date: string | null;
    symbol: string | null;
    quantity: number;
    amount: number;
    position_id: number;
    realized_pnl: number;
    is_income: boolean | null;
  }>;
  snapshot_columns: number;
  total_amount: number;
  warnings: string[];
}

/** 删除结果（POST /delete/ 的 data） */
export interface DanglingRefDeleteResult {
  log_id: number;
  deleted: number;
  total_amount: number;
  confirm_phrase: string;
}

/** 补全 / 删除的撤销结果 */
export interface RemediationUndoResult {
  restored: number;
  skipped: number;
  log_id: number;
}

/** 补全前预览：只算不改，并给出补完后可能可挂回的现存持仓 */
export function previewDanglingRefEnrich(params: {
  transaction_ids: number[];
  symbol?: string;
  trade_date?: string;
}): Promise<ApiResponse<DanglingRefEnrichPreview>> {
  return http.get<
    ApiResponse<DanglingRefEnrichPreview>,
    { transaction_ids: string; symbol?: string; trade_date?: string }
  >("/api/reconciliation/dangling-refs/enrich-preview/", {
    params: {
      transaction_ids: params.transaction_ids.join(","),
      symbol: params.symbol,
      trade_date: params.trade_date
    }
  });
}

/** 补全空字段（写操作，成功后凭 log_id 撤销） */
export function enrichDanglingRefs(payload: {
  transaction_ids: number[];
  symbol?: string;
  trade_date?: string;
  reason?: string;
  confirm: boolean;
}): Promise<ApiResponse<DanglingRefEnrichResult>> {
  return http.post<ApiResponse<DanglingRefEnrichResult>, unknown>(
    "/api/reconciliation/dangling-refs/enrich/",
    { data: payload }
  );
}

/** 撤销一次补全（幂等，列表由调用方重拉） */
export function undoDanglingRefEnrich(
  logId: number
): Promise<ApiResponse<RemediationUndoResult>> {
  return http.post<ApiResponse<RemediationUndoResult>, unknown>(
    "/api/reconciliation/dangling-refs/enrich-undo/",
    { data: { log_id: logId } }
  );
}

/** 删除前预览：只算不删，展示将删除的记录与完整快照列数 */
export function previewDanglingRefDelete(params: {
  transaction_ids: number[];
}): Promise<ApiResponse<DanglingRefDeletePreview>> {
  return http.get<
    ApiResponse<DanglingRefDeletePreview>,
    { transaction_ids: string }
  >("/api/reconciliation/dangling-refs/delete-preview/", {
    params: { transaction_ids: params.transaction_ids.join(",") }
  });
}

/** 显式删除（后端硬校验 confirm_phrase === "删除"，成功后凭 log_id 撤销） */
export function deleteDanglingRefs(payload: {
  transaction_ids: number[];
  reason?: string;
  confirm: boolean;
  confirm_phrase: string;
}): Promise<ApiResponse<DanglingRefDeleteResult>> {
  return http.post<ApiResponse<DanglingRefDeleteResult>, unknown>(
    "/api/reconciliation/dangling-refs/delete/",
    { data: payload }
  );
}

/** 撤销一次删除（按完整行快照恢复，列表由调用方重拉） */
export function undoDanglingRefDelete(
  logId: number
): Promise<ApiResponse<RemediationUndoResult>> {
  return http.post<ApiResponse<RemediationUndoResult>, unknown>(
    "/api/reconciliation/dangling-refs/delete-undo/",
    { data: { log_id: logId } }
  );
}

// ── 转股候选（#3644）────────────────────────────────────────────────────────
//
// #3607 把「可转债转股」的入账口径定为 `book_value_carryover`（账面价值结转、
// 转换日不确认损益），但入口只有 CLI。这组端点让用户看到候选并回答一句
// 「是转股 / 不是转股」：
//
// - 候选**不落库**，每次列表都是实时派生（流水金额、持仓均价一改就跟着变）；
// - 「不是转股」落一条忽略记录，幂等键是两条腿的流水 id 有序对；
// - 金额一律整数分（展示走 `centsToYuan`），价格是 4 位小数的最小单位
//   （`*_price_after_units` ÷ 1e4 得元）。

/** 下游卖出行的已实现重述（Δ 成本按份额摊到股腿之后的卖出上） */
export interface BondConversionDownstreamRow {
  transaction_id: number;
  type: string;
  quantity: number;
  realized_before_cents: number;
  realized_after_cents: number;
  absorbed_cents: number;
}

/** 一对转股候选（债腿 `withdraw` + 股腿 `deposit`，同日同账本、两个不同标的） */
export interface BondConversionCandidate {
  /** 两腿有序对 `bond_id:stock_id`：忽略与定位的幂等键 */
  pair_key: string;
  ledger_id: number;
  /** 入账口径，恒为 `book_value_carryover`（后端唯一口径，前端只展示不判断） */
  policy: string;
  bond_transaction_id: number;
  stock_transaction_id: number;
  bond_symbol: string;
  stock_symbol: string;
  /** 标的展示名（后端取 positions.name，回退 position_name）；null 时前端退回代码 */
  bond_name: string | null;
  stock_name: string | null;
  day: string | null;
  /** 债腿张数（份额已由后端转成「张」） */
  bond_quantity: number;
  bond_face_cents: number;
  bond_amount_before_cents: number;
  /** 结转后债腿金额 = 账面成本 ⇒ 转换日已实现恒为 0 */
  bond_book_cost_cents: number;
  bond_amount_after_cents: number;
  bond_price_after_units: number;
  stock_quantity: number;
  stock_amount_before_cents: number;
  stock_amount_after_cents: number;
  stock_price_after_units: number;
  /** 碎股现金（面值 − 股腿原金额），结转后它成为唯一的净现金流入 */
  fractional_cash_cents: number;
  face_diff_cents: number;
  face_tolerance_cents: number;
  /** 面值守恒是否通过；列表只返回通过的配对，故通常为 true */
  face_match: boolean;
  /** Δ 成本（结转后股腿金额 − 结转前），下游已实现的减少量严格等于它 */
  delta_cents: number;
  downstream: BondConversionDownstreamRow[];
}

/** 转股候选列表（GET /api/reconciliation/bond-conversions/ 的 data） */
export interface BondConversionCandidateList {
  candidates: BondConversionCandidate[];
  ignored_count: number;
}

/** 已忽略记录（写时快照；快照解析失败时标量字段降级为 null） */
export interface BondConversionIgnore {
  id: number;
  pair_key: string;
  bond_transaction_id: number | null;
  stock_transaction_id: number | null;
  bond_symbol: string | null;
  stock_symbol: string | null;
  bond_name: string | null;
  stock_name: string | null;
  day: string | null;
  reason: string | null;
  ignored_at: string | null;
}

/** 列出待确认的转股候选（已减掉忽略项；只读，不写任何表） */
export function listBondConversionCandidates(): Promise<
  ApiResponse<BondConversionCandidateList>
> {
  return http.get<ApiResponse<BondConversionCandidateList>, unknown>(
    "/api/reconciliation/bond-conversions/"
  );
}

/** 列出已忽略清单（撤销入口的数据源） */
export function listBondConversionIgnores(): Promise<
  ApiResponse<BondConversionIgnore[]>
> {
  return http.get<ApiResponse<BondConversionIgnore[]>, unknown>(
    "/api/reconciliation/bond-conversions/ignored/"
  );
}

/** 确认「是转股」→ 按账面价值结转（成组后该对不再出现在候选里） */
export function applyBondConversion(payload: {
  bond_transaction_id: number;
  stock_transaction_id: number;
  reason?: string;
}): Promise<
  ApiResponse<{
    log_id: number;
    group_no: string;
    bond_book_cost_cents: number;
    fractional_cash_cents: number;
    realized_delta_cents: number;
  }>
> {
  return http.post<
    ApiResponse<{
      log_id: number;
      group_no: string;
      bond_book_cost_cents: number;
      fractional_cash_cents: number;
      realized_delta_cents: number;
    }>,
    unknown
  >("/api/reconciliation/bond-conversions/apply/", { data: payload });
}

/** 确认「不是转股」→ 记幂等忽略（同一对重复点不报错） */
export function ignoreBondConversion(
  bondTxnId: number,
  stockTxnId: number,
  payload?: { reason?: string }
): Promise<ApiResponse<{ id: number; pair_key: string; created: boolean }>> {
  return http.post<
    ApiResponse<{ id: number; pair_key: string; created: boolean }>,
    unknown
  >(`/api/reconciliation/bond-conversions/${bondTxnId}/${stockTxnId}/ignore/`, {
    data: payload ?? {}
  });
}

/** 撤销忽略（按记录 id；幂等：已不存在返回 deleted=false） */
export function undoBondConversionIgnore(
  ignoreId: number
): Promise<ApiResponse<{ deleted: boolean }>> {
  return http.request<ApiResponse<{ deleted: boolean }>>(
    "delete",
    `/api/reconciliation/bond-conversions/ignored/${ignoreId}/`
  );
}

// ── 分红记账证据缺口（2026-12-18）：缺买入流水 / 分红早于建仓 ───────────────────

/** 一条「有分红流水但买入证据不足」的持仓 */
export interface DividendEvidenceItem {
  position_id: number;
  symbol: string;
  name: string;
  asset_type: string | null;
  ledger_id: number | null;
  account_name: string | null;
  /** 当前账上份额（份） */
  quantity_now: number;
  dividend_count: number;
  first_dividend_date: string;
  /** 首笔买入日（含仅金额的历史买入）；no_buy_flow 时为 null */
  first_buy_date: string | null;
  /**
   * no_buy_flow（含只有卖出）/ dividend_before_buy / dividend_before_buy_manual /
   * buy_flow_missing_shares（买入早于首笔分红，但历史买入缺数量/份额）
   */
  reason:
    | "no_buy_flow"
    | "dividend_before_buy"
    | "dividend_before_buy_manual"
    | "buy_flow_missing_shares";
  /** 已有买入且存在自动现金分红、可重算（no_buy_flow 必须先补流水） */
  recomputable: boolean;
  remedy: {
    action: "add_buy_flow" | "fill_buy_shares" | "recompute" | "manual_review";
    hint: string;
  };
}

/** `GET /api/reconciliation/dividend-buy-evidence/` 的 data 信封 */
export interface DividendEvidenceList {
  items: DividendEvidenceItem[];
  total: number;
}

/** 只读扫描：分红流水缺买入证据 / 分红早于建仓 */
export function getDividendBuyEvidence(): Promise<
  ApiResponse<DividendEvidenceList>
> {
  return http.get<ApiResponse<DividendEvidenceList>, unknown>(
    "/api/reconciliation/dividend-buy-evidence/"
  );
}

/** 重算前预览（只读）：会清除哪些自动现金分红 */
export interface DividendRecomputePreview {
  position_id: number;
  symbol: string;
  has_buy_flow: boolean;
  to_delete: {
    id: number;
    trade_date: string | null;
    amount: number;
    notes: string | null;
  }[];
  total: number;
}

export function previewDividendRecompute(
  positionId: number
): Promise<ApiResponse<DividendRecomputePreview>> {
  return http.get<ApiResponse<DividendRecomputePreview>, unknown>(
    "/api/reconciliation/dividend-buy-evidence/preview/",
    { params: { position_id: positionId } }
  );
}

/** 清除按错误份额记的自动现金分红（写操作，可撤销） */
export function recomputeDividendEvidence(payload: {
  position_id: number;
  confirm: boolean;
}): Promise<
  ApiResponse<{
    position_id: number;
    symbol: string;
    deleted: number;
    log_id: number;
  }>
> {
  return http.post<
    ApiResponse<{
      position_id: number;
      symbol: string;
      deleted: number;
      log_id: number;
    }>,
    unknown
  >("/api/reconciliation/dividend-buy-evidence/recompute/", { data: payload });
}

/** 撤销一次重算：按快照恢复被清除的分红流水 */
export function undoDividendRecompute(
  logId: number
): Promise<ApiResponse<{ restored: number; skipped: number; log_id: number }>> {
  return http.post<
    ApiResponse<{ restored: number; skipped: number; log_id: number }>,
    unknown
  >("/api/reconciliation/dividend-buy-evidence/recompute-undo/", {
    data: { log_id: logId }
  });
}
