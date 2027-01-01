/**
 * 完整记账页的纯函数层（#980 拆分）。
 *
 * 抽出来的都是「同一份判定在模板和脚本里各写一遍」的东西：
 * 模板用它们决定渲染哪个表单分支，脚本用它们决定「确认记账」走买入还是卖出提交。
 * 两边一旦写歪（比如模板加了 `drip` 分支而脚本没跟上），表现是点了没反应或提交错通道——
 * 比报错更难发现，所以收成一处、由单测钉住。
 *
 * 这里不 import 任何组件 / 路由 / 请求，保证可在 node 环境直接跑。
 */

/**
 * 证券账户可用的操作。
 *
 * `bond_redeem`（债券兑付）**只在这里**：它是「一次事件把持仓清零 + 金额由交割单给定」，
 * 与卖出的「价格 × 数量」口径不同（见 `position_bond_command` 文件头三处刻意不同），
 * 且必须看得见到账净额才能核对。记一笔是两字段快速录入，装不下这条口径，故不进记一笔。
 */
export type StockOpType =
  | "buy"
  | "sell"
  | "dividend"
  | "split"
  | "transfer"
  | "bond_redeem"
  | "bond_convert";

/** 基金 / 银行（类现金）账户可用的操作 */
export type FundOpType =
  "subscribe" | "redeem" | "dividend_reinvest" | "split" | "convert" | "drip";

/** 提交通道：`useQuickEntrySubmit` 认这四个（其余操作自带提交按钮，不走全局确认） */
export type SubmitOpType = "buy" | "sell" | "dividend" | "bond_redeem";

/** 账户 `ledger_type`，只关心本页会分流到的几种 */
export type LedgerType = string | null | undefined;

/** 基金组（fund / bank）才有的操作，判定里反复出现 */
const FUND_LIKE = ["fund", "bank"];

/** 交易所前缀（SH/SZ/BJ）：symbol 的场内形态判据（与后端 core/venues 同口径） */
export const EXCHANGE_PREFIX_RE = /^(SH|SZ|BJ)/;

export function isFundLike(type: LedgerType): boolean {
  return FUND_LIKE.includes(type ?? "");
}

/**
 * 是否「卖出类」操作：证券卖出 / 基金赎回。
 * 影响账户下拉的可选项（只留可卖出的）和是否显示「新建账户」。
 */
export function isSellLikeOf(
  ledgerType: LedgerType,
  stockOpType: StockOpType,
  fundOpType: FundOpType
): boolean {
  if (ledgerType === "stock") return stockOpType === "sell";
  if (isFundLike(ledgerType)) return fundOpType === "redeem";
  return false;
}

/** 分红 / 红利再投：复用同一张 DividendForm，按操作类型切子模式 */
export function isDividendLikeOf(
  ledgerType: LedgerType,
  stockOpType: StockOpType,
  fundOpType: FundOpType
): boolean {
  if (ledgerType === "stock") return stockOpType === "dividend";
  if (isFundLike(ledgerType)) return fundOpType === "dividend_reinvest";
  return false;
}

/** 送股 / 拆分：同样复用 DividendForm */
export function isSplitOf(
  ledgerType: LedgerType,
  stockOpType: StockOpType,
  fundOpType: FundOpType
): boolean {
  if (ledgerType === "stock") return stockOpType === "split";
  if (isFundLike(ledgerType)) return fundOpType === "split";
  return false;
}

/**
 * DividendForm 的 mode 入参。
 * 原写法是模板里的三元套三元，搬到函数里是为了让「split 优先于 dividend」这条
 * 优先级有名字——两个标志位不会同时为真，但阅读顺序曾经暗示它们会。
 */
export function dividendModeOf(
  isSplit: boolean,
  ledgerType: LedgerType,
  stockOpType: StockOpType
): "split" | "dividend" | "dividend_reinvest" {
  if (isSplit) return "split";
  return stockOpType === "dividend" ? "dividend" : "dividend_reinvest";
}

/**
 * 债券兑付：把一只债券持仓按到账净额清零。
 *
 * 只有证券账户有债券（基金账户的「赎回」是另一条路径），故与 `isSellLikeOf` 不同——
 * 它**不**依赖 fundOpType，基金账户永远为 false。
 */
export function isRedeemLikeOf(
  ledgerType: LedgerType,
  stockOpType: StockOpType
): boolean {
  return ledgerType === "stock" && stockOpType === "bond_redeem";
}

/** 可转债转股：与兑付一样只走证券账户、自带提交按钮（不归入全局确认） */
export function isBondConvertOf(
  ledgerType: LedgerType,
  stockOpType: StockOpType
): boolean {
  return ledgerType === "stock" && stockOpType === "bond_convert";
}

/**
 * 「确认记账」实际走哪条提交通道。
 * 分红类（含拆分）归 dividend，卖出 / 赎回归 sell，兑付归 bond_redeem，
 * 其余（买入 / 申购 / 定投）归 buy。
 *
 * 兑付单独一条通道而不是复用 sell：两者载荷不同（兑付给 `net_amount`，卖出给
 * `avg_price × quantity`），混用会把「到账净额」当成成交价，利息与代扣税静默丢失。
 */
export function submitOpTypeOf(
  isDividendLike: boolean,
  isSplit: boolean,
  stockOpType: StockOpType,
  fundOpType: FundOpType
): SubmitOpType {
  if (isDividendLike || isSplit) return "dividend";
  if (stockOpType === "bond_redeem") return "bond_redeem";
  return stockOpType === "sell" || fundOpType === "redeem" ? "sell" : "buy";
}

/**
 * 操作类型的展示分组：**主组**（天天用：买入 / 卖出 / 分红）与**副组**
 * （一年几次：送股拆分 / 转托管 / 债券兑付）。
 *
 * 为什么分组而不是继续平铺：2026-12 加进「债券兑付」后证券组是 6 项、基金组也是 6 项，
 * 375px 下换三行，稀有条目与买入抢同等注意力；而它们的使用频率差两个数量级。
 * 分组只改**排布**（一条竖分隔线），不改尺寸、不改颜色 —— 用明度区分会让副组读成
 * 「禁用」，用户点一下没反应就会以为坏了。
 */
export interface OpOption {
  value: string;
  label: string;
}

export interface OpLayout {
  primary: OpOption[];
  secondary: OpOption[];
}

const STOCK_OP_ORDER: StockOpType[] = [
  "buy",
  "sell",
  "dividend",
  "split",
  "transfer",
  "bond_redeem",
  "bond_convert"
];
const FUND_OP_ORDER: FundOpType[] = [
  "subscribe",
  "redeem",
  "dividend_reinvest",
  "split",
  "convert",
  "drip"
];

const STOCK_OP_LABELS: Record<StockOpType, string> = {
  buy: "买入",
  sell: "卖出",
  dividend: "现金分红",
  split: "送股拆分",
  transfer: "转托管",
  bond_redeem: "债券兑付",
  bond_convert: "可转债转股"
};

const FUND_OP_LABELS: Record<FundOpType, string> = {
  subscribe: "申购",
  redeem: "赎回",
  dividend_reinvest: "红利再投",
  split: "送股拆分",
  convert: "转换",
  drip: "定投"
};

/** 主组：高频。副组：低频但必须能点到（不是「更多」菜单里的二级入口）。 */
const PRIMARY_OF: Record<string, string[]> = {
  stock: ["buy", "sell", "dividend"],
  fund: ["subscribe", "redeem", "dividend_reinvest"]
};

/** `ledgerType` → 该渲染哪一组的操作项；非证券 / 非基金返回 null（整块不渲染） */
export function opLayoutOf(ledgerType: LedgerType): OpLayout | null {
  const kind =
    ledgerType === "stock" ? "stock" : isFundLike(ledgerType) ? "fund" : null;
  if (!kind) return null;
  const order = kind === "stock" ? STOCK_OP_ORDER : FUND_OP_ORDER;
  const labels: Record<string, string> =
    kind === "stock" ? STOCK_OP_LABELS : FUND_OP_LABELS;
  const primarySet = new Set(PRIMARY_OF[kind]);
  const toOption = (value: string): OpOption => ({
    value,
    label: labels[value] ?? value
  });
  return {
    primary: order.filter(v => primarySet.has(v)).map(toOption),
    secondary: order.filter(v => !primarySet.has(v)).map(toOption)
  };
}

/** 操作类型的中文名（页头上下文「华泰证券 · 卖出」用）；取不到就原样返回枚举值 */
export function opLabelOf(
  ledgerType: LedgerType,
  stockOpType: StockOpType,
  fundOpType: FundOpType
): string {
  const layout = opLayoutOf(ledgerType);
  if (!layout) return "";
  const value = ledgerType === "stock" ? stockOpType : fundOpType;
  const found = [...layout.primary, ...layout.secondary].find(
    o => o.value === value
  );
  return found?.label ?? value;
}

/** 未实现分支的占位文案：把枚举值翻成中文，翻不出来就原样显示 */ export function getFundOpLabel(
  type: string
): string {
  // 标签唯一来源是上面的两个 LABELS 表；这里只是把「基金组 + 兑付」合成一张查询表，
  // 免得占位文案与新加的操作类型脱节（曾经两处各写一份，加了兑付后漏了一处）。
  const map: Record<string, string> = {
    ...FUND_OP_LABELS,
    bond_redeem: STOCK_OP_LABELS.bond_redeem,
    bond_convert: STOCK_OP_LABELS.bond_convert
  };
  return map[type] || type;
}

/**
 * 极简建账时随渠道下发的费率初值，与账户页 `CreateAccountDialog` 保持一致：
 * 场外基金申购费 1 折，证券佣金万 2.5（免五）。
 *
 * 这里只给这两类渠道配初值——其余渠道后端有自己的默认值，前端不越权写死。
 */
export function quickAddFeeConfig(
  channel: string
): Record<string, unknown> | undefined {
  if (channel === "fund_platform") return { subscription_discount: 0.1 };
  if (channel === "securities")
    return { commission: { rate: 0.00025, min: null } };
  return undefined;
}
