/**
 * 买入表单的默认值（#980 拆分时留在 BuyForm.vue）。
 *
 * 之所以搬出来：买入手续费对股票/ETF 也开放后，页面逼近 400 行门禁，
 * 而「默认值」与「重记一笔」「载荷组装」一样，属于不依赖组件状态的可搬迁数据。
 * 每次调用都返回新对象 —— 若共享同一个对象，`Object.assign(form, default)` 之外的
 * 任何就地修改都会污染下一次重置。
 */
export function createBuyFormDefaults() {
  return {
    ledger_id: null as number | null,
    symbol: "",
    name: "",
    market: "CN_A",
    type: "stock",
    price: undefined as number | undefined,
    trade_date: new Date().toISOString().slice(0, 10),
    confirm_date: "",
    fee: 0 as number | undefined,
    allocation: "longterm",
    notes: "",
    isAfter15: false,
    currency: "CNY",
    buyAmount: undefined as number | undefined,
    shares: undefined as number | undefined,
    plan_id: undefined as number | undefined
  };
}

/**
 * 「只记金额」的品类：投顾组合 / 银行理财没有份额、净值与价格（D70 / D121）。
 *
 * 返回品类名而不是布尔，因为金额提示语两者不同（见 `BuyAmountField.hint`）；
 * 其余品类返回 `null`。
 */
export function balanceKindOf(
  type: string
): "portfolio" | "bank_wealth" | null {
  return type === "portfolio" || type === "bank_wealth" ? type : null;
}

/**
 * 「15:00 前后」切换是否可见。
 *
 * 判据 = 走**净值确认**的那几条路：基金 / 银行账户（任何品种），
 * 以及证券账户里的基金品种（场内 LOF 申购，D139 同口径）。
 * 股票 / ETF / 转债是当日撮合成交，没有「收盘后算下一交易日」这回事。
 *
 * 与默认值同属「不依赖组件状态的可搬迁判定」，故与 `createBuyFormDefaults` 同住；
 * 从 `BuyForm.vue` 搬出的直接原因是它逼近 400 行门禁（同 #980 的拆分理由）。
 */
export function isAfter15Visible(
  ledgerType: string | null | undefined,
  securityType: string | null | undefined
): boolean {
  if (ledgerType === "fund" || ledgerType === "bank") return true;
  return ledgerType === "stock" && securityType === "fund";
}
