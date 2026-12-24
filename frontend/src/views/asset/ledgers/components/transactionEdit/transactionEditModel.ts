/**
 * 编辑交易弹窗的口径（#980 拆分时抽出）。
 *
 * 三处「看起来是 UI、实际是业务口径」的东西收在这里：
 * - **金额为权威**：基金按「金额 → 份额」反算，股票按「数量 × 单价」正算毛额
 *   （手续费单列，不加进金额——见 `recalcAmount`）；
 *   两边都保留 4 / 2 位小数的 `Math.round` 而不是 `toFixed`（后者返回字符串，会污染数字输入框）；
 * - **资产类型的四级兜底**（外部传入 → asset_type → type → security_type → position_type）；
 * - **份额与该不该被反算覆盖**：靠调用方的 `sharesTouched` 标志，这里只负责算。
 */
import type { LedgerTransactionUpdateInput } from "@/api/ledger";
import type { DividendMode } from "@/constants";
import {
  typeLabelOf,
  type TransactionRow
} from "@/components/TransactionTable/model";

/** 编辑弹窗的表单模型 */
export interface TransactionEditForm {
  quantity: number | null;
  price: number | null;
  amount: number | null;
  fee: number | null;
  /**
   * **日期框里显示的那一天**，不一定是流水的 `trade_date`。
   *
   * 库里 `trade_date` 可以为空（全库 2673 条里 1483 条如此，`confirm_date` 都有值）。
   * 以前这里只取 `trade_date`，日期框就是空的：必填项空着，用户哪怕只想改备注，
   * 也得先编一个日期才能保存——等于把「确认日」伪造成「成交日」，基金 T+1 会错一天。
   * 现在回落到 `confirm_date`（见 `formSnapshotOf`），写回时由
   * `buildUpdatePayload` 的 `writeTradeDate` 决定要不要真的落库。
   */
  trade_date: string | null;
  confirm_date: string | null;
  notes: string;
  /** 分红方式：非分红 / 未知为 null；现金 / 再投对应后端派生结果 */
  dividend_mode: DividendMode | null;
}

/** 日期框里的值是从哪来的：流水自己的成交日 / 回落的确认日 / 两个都没有 */
export type TradeDateOrigin = "trade" | "confirm" | "none";

/** 基金类（含货币基金）按份额（小数）处理；其余按股 / 张（整数） */
export interface TxnRecordLike {
  id?: number;
  ledger_id?: number;
  position_id?: number | null;
  symbol?: string;
  import_hash?: string | null;
  asset_type?: string;
  type?: string;
  security_type?: string;
  position_type?: string;
  txn_type?: string;
  display_type?: string | null;
  conversion?: import("@/api/transactions").ConversionMeta | null;
  transfer?: import("@/api/transactions").TransferMeta | null;
  transfer_group?:
    import("@/components/TransactionTable/model").TransferGroupInfo | null;
  quantity?: number | null;
  price?: number | null;
  amount?: number | null;
  fee?: number | null;
  trade_date?: string | null;
  confirm_date?: string | null;
  notes?: string | null;
  /** 分红方式（后端派生）；非分红为 null / undefined */
  dividend_mode?: DividendMode | null;
  /** 配对再投买入的净值（元）/ 份额（份） */
  reinvest_nav?: number | null;
  reinvest_shares?: number | null;
}
const asTxn = (v: object): TxnRecordLike => v as TxnRecordLike;

/**
 * 保存成功后是否需要重拉列表：分红行可能新增 / 删除配对买入，局部 assign 追不上。
 *
 * 四个宿主共用这一条判据——各写一份 `dividend_mode != null` 迟早会漏掉一个；
 * `reload` 完成后再通知外层（emit / 汇总刷新），避免「列表已变、外层数字还是旧的」。
 */
export function reloadAfterDividendEdit(
  record: { dividend_mode?: DividendMode | null } | null | undefined,
  reload: () => Promise<unknown> | unknown,
  notify?: () => void
): boolean {
  if (record?.dividend_mode == null) return false;
  void Promise.resolve()
    .then(reload)
    .finally(() => notify?.());
  return true;
}

/** 分红类流水（现金分红两个历史码都认） */
export function isDividendRecord(record: TxnRecordLike): boolean {
  const type = (record?.txn_type || record?.type || "").toLowerCase();
  return type === "dividend" || type === "dividend_cash";
}

/**
 * 分红方式可编辑的流水：后端只接受 `txn_type='dividend'`。
 *
 * `dividend_cash` 只展示类型、不提供切换——`dividend_service` 的统计集合当前不含它，
 * 允许切换会造出「已再投但统计不认」的新分叉。
 */
export function isDividendModeEditable(record: TxnRecordLike): boolean {
  return (record?.txn_type || record?.type || "").toLowerCase() === "dividend";
}

/**
 * 类型标签：复用流水表格的唯一实现（`typeLabelOf`），转换 / 转托管按角色显示。
 *
 * 弹窗拿到的行来自四个宿主，字段名不统一（`type` vs `txn_type`），这里做一次适配，
 * 不另写一份「类型 → 中文」映射。
 */
export function transactionTypeLabelOf(record: TxnRecordLike): string {
  const t = asTxn(record || {});
  return typeLabelOf({
    id: t.id ?? 0,
    type: t.type || t.txn_type || "",
    display_type: t.display_type ?? null,
    conversion: t.conversion ?? null,
    transfer: t.transfer ?? null,
    transfer_group: t.transfer_group ?? null
  } as TransactionRow);
}

export const FUND_ASSET_TYPES = ["fund", "money_fund"];

/** 证券类：卖出价区间校验与日期联动只对这几类生效 */
export const STOCK_ASSET_TYPES = ["stock", "etf", "bond", "convertible"];

/**
 * 资产类型：优先用外部传入，否则从交易记录里逐字段兜底。
 *
 * 四级兜底不是洁癖——同一条流水在三个入口（账户详情 / 持仓流水抽屉 / 流水列表）
 * 拿到的对象字段并不一致：有的带 `asset_type`，有的只有 `type`。
 */
export function resolveAssetType<T extends object>(
  raw: T,
  override?: string
): string {
  const record = asTxn(raw);
  return (
    override ||
    record?.asset_type ||
    record?.type ||
    record?.security_type ||
    record?.position_type ||
    ""
  );
}

export function isFundAssetType(assetType: string): boolean {
  return FUND_ASSET_TYPES.includes(assetType);
}

export function isStockAssetType(assetType: string): boolean {
  return STOCK_ASSET_TYPES.includes(assetType);
}

/**
 * 金额是否允许为负（目前只有红利税：库里存负值，表格按展示口径取正）。
 *
 * `el-input-number` 传 `min=0` 时会把负的 `modelValue` **夹成 0 并回写**，
 * 于是打开弹窗就把 −3.80 改写为 0，点保存后数据真的被抹掉（2026-12-16 实测）。
 * 这里按「类型或原值」识别，避免只认类型时漏掉历史脏数据。
 */
export function allowsNegativeAmount(record: TxnRecordLike): boolean {
  const type = (record?.txn_type || record?.type || "").toLowerCase();
  return type === "dividend_tax" || Number(record?.amount) < 0;
}

/** 份额 / 数量的步进与精度：基金 4 位小数，股票 1 股 */
export function quantityMeta(assetType: string): {
  precision: number;
  step: number;
} {
  return isFundAssetType(assetType)
    ? { precision: 4, step: 0.0001 }
    : { precision: 0, step: 1 };
}

/**
 * 基金：由金额反算份额 `(amount - fee) / nav`，保留 4 位小数。
 *
 * 条件不满足返回 `null`（调用方不写回），而不是返回 0——写 0 会把用户刚填的份额清掉。
 */
export function recalcShares(
  amount: number | null | undefined,
  price: number | null | undefined,
  fee: number | null | undefined
): number | null {
  if (
    amount == null ||
    price == null ||
    Number(price) <= 0 ||
    Number(amount) < 0
  )
    return null;
  return (
    Math.round(((Number(amount) - Number(fee || 0)) / Number(price)) * 10000) /
    10000
  );
}

/**
 * 基金：由份额正算金额 `份额 × 净值 + 手续费`，保留 2 位小数。
 *
 * 与 {@link recalcShares} 互为逆运算，供 Last-write-wins 的「份额权威」方向使用：
 * 用户最后改的是份额时，金额必须跟着份额走（而不是反过来把份额盖掉）。
 * 条件不满足返回 `null` 表示不该写回。
 */
export function recalcAmountFromShares(
  quantity: number | null | undefined,
  price: number | null | undefined,
  fee: number | null | undefined
): number | null {
  if (
    quantity == null ||
    price == null ||
    Number(price) <= 0 ||
    Number(quantity) < 0
  )
    return null;
  return (
    Math.round((Number(quantity) * Number(price) + Number(fee || 0)) * 100) /
    100
  );
}

/**
 * 股票 / 可转债：由数量正算金额 `qty × price`（**毛额**），保留 2 位小数。
 *
 * 为什么**不把手续费加进去**（阶段 0 口径修正）：交易流水的 `amount` 全场统一是
 * **成交毛额**，费用单独记在 `fee`：
 *
 * - 卖出写入侧 `position_service.process_sell_or_withdraw` 落 `价格×数量`；
 * - 买入写入侧同（非 balance 模式落 `价格×数量`）；
 * - 编辑接口在调用方未显式给 `amount` 时也按 `价格×数量` 重算毛额
 *   （`ledger_write_service.update_ledger_transaction`）。
 *
 * 此前这里写 `qty × price + fee`，只有 `fee = 0` 时才与后端一致；一旦开始记费用
 * （股票卖出费用可填之后），编辑一次就会把成交额写成「毛额 + 费用」，
 * 而「卖出回款净额 = amount − fee」在别处已经减过一次，等于重复扣减。
 *
 * 同样返回 `null` 表示「不该写回」。
 */
export function recalcAmount(
  quantity: number | null | undefined,
  price: number | null | undefined
): number | null {
  if (
    quantity == null ||
    price == null ||
    Number(quantity) < 0 ||
    Number(price) < 0
  )
    return null;
  return Math.round(Number(quantity) * Number(price) * 100) / 100;
}

/**
 * 提交前核对：按金额侧反算出的份额，与表单里份额的相对偏差。
 *
 * 返回 `null` 表示「这一对无法用金额/净值口径判定」（净值缺失、金额或份额非正），
 * 此时调用方应跳过校验而不是拦截。Last-write-wins 下两侧通常已经自洽（偏差≈0），
 * 这个函数只兜住异步净值回填等边界导致的最终不一致。
 */
export function shareMismatchRatio(
  amount: number | null | undefined,
  quantity: number | null | undefined,
  price: number | null | undefined,
  fee: number | null | undefined
): number | null {
  if (amount == null || quantity == null || price == null) return null;
  if (Number(amount) <= 0 || Number(quantity) <= 0 || Number(price) <= 0)
    return null;
  const expected = recalcShares(amount, price, fee);
  if (expected == null || expected <= 0) return null;
  return Math.abs(Number(quantity) - expected) / expected;
}

/**
 * 日期框取值的来源。判据只有一条：**流水自己有没有成交日**。
 *
 * `trade_date` 与 `confirm_date` 在库里 2673 条中只有 20 条不相等（基金 T+1），
 * 所以「有 trade_date 就用它」永远是首选；回落只发生在 `trade_date` 为空时。
 */
export function tradeDateOriginOf<T extends object>(raw: T): TradeDateOrigin {
  const t = asTxn(raw || {});
  if (t.trade_date) return "trade";
  if (t.confirm_date) return "confirm";
  return "none";
}

/**
 * 打开弹窗时的表单快照（与交易记录逐字段对齐）。
 *
 * 日期框回落 `confirm_date`：`trade_date` 为空时若给 null，必填校验立刻报错，
 * 用户看到的是一张「明明有日期、却说你没填」的表单（owner 2026-11-13 截图）。
 * 回落只影响**显示**，写不写回由 `buildUpdatePayload` 的 `writeTradeDate` 决定。
 */
export function formSnapshotOf<T extends object>(raw: T): TransactionEditForm {
  const t = asTxn(raw || {});
  const isDividend = isDividendRecord(t);
  const mode = isDividend ? (t.dividend_mode ?? null) : null;
  const reinvest = mode === "reinvest";
  return {
    // 再投条款存在配对 buy 上；分红行自身的 quantity / price 已归零。
    // 现金分红保留原值：老数据可能把再投份额手填在分红行上，切到再投时可直接复用。
    quantity: reinvest
      ? (t.reinvest_shares ?? t.quantity ?? null)
      : (t.quantity ?? null),
    price: reinvest ? (t.reinvest_nav ?? t.price ?? null) : (t.price ?? null),
    amount: t.amount ?? null,
    fee: t.fee ?? null,
    trade_date: t.trade_date || t.confirm_date || null,
    confirm_date: t.confirm_date || null,
    notes: t.notes ?? "",
    dividend_mode: mode
  };
}

/** 关闭弹窗后的空表单（基线要一起清，否则 `isDirty` 恒为 true） */
export function blankForm(): TransactionEditForm {
  return {
    quantity: null,
    price: null,
    amount: null,
    fee: null,
    trade_date: null,
    confirm_date: null,
    notes: "",
    dividend_mode: null
  };
}

/**
 * 保存请求体：只提交可编辑的 7 个字段，空日期转 null。
 *
 * `writeTradeDate: false` 用于「日期框里显示的是回落的确认日、用户没改过」这一态：
 * 后端对 `trade_date: null` 是 **no-op**（`ledger_write_service.update_ledger_transaction`
 * 只在非 null 时赋值），所以传 null 等于「保持原样」；反过来，把回落的确认日当真写进
 * `trade_date`，就是把确认日伪造成成交日（基金 T+1 会整体错一天），而且此后无法区分。
 */
export function buildUpdatePayload(
  form: TransactionEditForm,
  options: {
    writeTradeDate?: boolean;
    /** 编辑的是分红行：份额 / 净值不再是这一行的字段，不能回写 */
    isDividend?: boolean;
    /** 用户是否真的切换过分红方式（避免把缓存缺失当成「改为现金」） */
    dividendModeChanged?: boolean;
  } = {}
): LedgerTransactionUpdateInput {
  const common: LedgerTransactionUpdateInput = {
    amount: form.amount,
    trade_date:
      options.writeTradeDate === false ? null : form.trade_date || null,
    confirm_date: form.confirm_date || null,
    notes: form.notes
  };

  if (options.isDividend) {
    if (form.dividend_mode === "reinvest") {
      return {
        ...common,
        dividend_mode: "reinvest",
        reinvest_nav: form.price ?? undefined,
        reinvest_shares: form.quantity ?? undefined
      };
    }
    // 现金分红：只有用户真的切换过才传 mode，避免旧缓存缺字段时误删配对 buy。
    return options.dividendModeChanged
      ? { ...common, dividend_mode: "cash" }
      : common;
  }

  return {
    ...common,
    quantity: form.quantity,
    price: form.price,
    fee: form.fee
  };
}
