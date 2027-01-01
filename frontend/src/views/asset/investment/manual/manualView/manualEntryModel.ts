/**
 * 完整记账页的纯函数层（#980 拆分；M29 改为后端操作目录驱动，#4291）。
 *
 * 抽出来的都是「同一份判定在模板和脚本里各写一遍」的东西：
 * 模板用它们决定渲染哪个表单分支，脚本用它们决定「确认记账」走买入还是卖出提交。
 * 两边一旦写歪（比如模板加了 `fund_drip` 分支而脚本没跟上），表现是点了没反应或提交错通道——
 * 比报错更难发现，所以收成一处、由单测钉住。
 *
 * ## 操作集不再硬编码（M29/P3）
 *
 * 可选操作、中文名、主副分组全部来自后端 `GET /api/meta/asset-operations/?ledger_type=...`
 * （唯一真相源 `core/operation_specs.py`）。本文件只留**表单派发映射**（`OP_FORMS`：
 * 哪个操作码由哪张表单承接）——那不是操作列表：后端已登记但本页还没实现表单的码
 * （如 `bond_interest`）不进操作切换栏，免得点进去只看到「功能开发中」的死胡同。
 *
 * 这里不 import 任何组件 / 路由 / 请求，保证可在 node 环境直接跑。
 */

/** 操作码：canonical 码（与后端 `operation_specs.py` 同源）；本页只做分发、不维护清单 */
export type OpCode = string;

/** 提交通道：`useQuickEntrySubmit` 认这四个（其余操作自带提交按钮，不走全局确认） */
export type SubmitOpType = "buy" | "sell" | "dividend" | "bond_redeem";

/** 账户 `ledger_type`，只关心本页会分流到的几种 */
export type LedgerType = string | null | undefined;

/** 账户组：证券账户 ↔ 基金 / 银行（类现金）共用一套操作 */
export type LedgerKind = "stock" | "fund";

/** 表单形态：决定模板渲染哪张表单（与后端 `group` 无关） */
export type ManualFormKind =
  | "buy"
  | "sell"
  | "dividend"
  | "split"
  | "dividend_reinvest"
  | "fund_convert"
  | "bond_redeem"
  | "bond_convert"
  | "transfer";

/** 后端操作目录里本页用到的字段（结构化声明，避免模型层反向依赖 api 层） */
export interface OpCatalogItem {
  code: string;
  label: string;
  /** 后端分组：primary 高频 / secondary・event 低频 */
  group?: string;
  /** 是否可在「完整记账」页手动录入 */
  manual?: boolean;
}

/** 操作类型切换栏的一项 */
export interface OpOption {
  value: string;
  label: string;
}

export interface OpLayout {
  primary: OpOption[];
  secondary: OpOption[];
}

/** 基金组（fund / bank）才有的操作，判定里反复出现 */
const FUND_LIKE = ["fund", "bank"];

/** 交易所前缀（SH/SZ/BJ）：symbol 的场内形态判据（与后端 core/venues 同口径） */
export const EXCHANGE_PREFIX_RE = /^(SH|SZ|BJ)/;

export function isFundLike(type: LedgerType): boolean {
  return FUND_LIKE.includes(type ?? "");
}

/** `ledger_type` → 账户组（证券 / 基金）；房产等其余类型返回 null */
export function ledgerKindOf(type: LedgerType): LedgerKind | null {
  if (type === "stock") return "stock";
  return isFundLike(type) ? "fund" : null;
}

/** 各账户组的默认操作码（首次选中账户 / 当前码不在可选集时的回退落点） */
export const DEFAULT_OP_OF: Record<LedgerKind, OpCode> = {
  stock: "buy",
  fund: "fund_subscribe"
};

export function defaultOpOf(type: LedgerType): OpCode | null {
  const kind = ledgerKindOf(type);
  return kind ? DEFAULT_OP_OF[kind] : null;
}

/**
 * 表单派发映射：操作码 → 挂在当前账户组下的哪张表单。
 *
 * `kinds` 是「该码在哪个账户组才成立」的闸门：`sell` 只属证券（基金是 `fund_redeem`），
 * 反向也一样。它同时让「旧目录 / 错目录」不会漏进不成立的选项。
 */
const OP_FORMS: Record<OpCode, { form: ManualFormKind; kinds: LedgerKind[] }> =
  {
    buy: { form: "buy", kinds: ["stock"] },
    // 配股缴款 / 新股中签缴款：字段与买入同构（symbol/quantity/avg_price/trade_date…），
    // 复用 BuyForm，只是提交的 op_type 记成自身码（后端按买入执行器落库、operation_code 记自身）。
    stock_rights: { form: "buy", kinds: ["stock"] },
    stock_ipo_allot: { form: "buy", kinds: ["stock"] },
    sell: { form: "sell", kinds: ["stock"] },
    dividend_cash: { form: "dividend", kinds: ["stock", "fund"] },
    // 红利税补扣：与现金分红同一「选持仓 + 金额」形态（DividendForm mode=dividend_tax），
    // 提交 amount（正数税额，后端落负值扣税流水，不改持仓）。
    dividend_tax: { form: "dividend", kinds: ["stock"] },
    split: { form: "split", kinds: ["stock", "fund"] },
    bond_redeem: { form: "bond_redeem", kinds: ["stock"] },
    bond_convert: { form: "bond_convert", kinds: ["stock"] },
    // 后端目录里 transfer 的 ledger_types 含 fund / bank，但 VenueTransferForm 目前只做
    // 证券侧（场内 ⇄ 场外 LOF 转托管）；基金侧留待 P4 再放开 → 暂只在 stock 渲染，
    // 不显示按钮（避免点进去出「功能开发中」）。
    transfer: { form: "transfer", kinds: ["stock"] },
    fund_subscribe: { form: "buy", kinds: ["fund"] },
    fund_drip: { form: "buy", kinds: ["fund"] },
    fund_redeem: { form: "sell", kinds: ["fund"] },
    dividend_reinvest: { form: "dividend_reinvest", kinds: ["fund"] },
    fund_convert: { form: "fund_convert", kinds: ["fund"] }
  };

/**
 * 表单派发：操作码在当前账户组由哪张表单承接。
 *
 * 返回 null = 本页没有对应实现（不在操作切换栏渲染）；这是「派发映射」，不是操作列表。
 */
export function formOfOp(
  ledgerType: LedgerType,
  opCode: OpCode | null | undefined
): ManualFormKind | null {
  const kind = ledgerKindOf(ledgerType);
  if (!kind || !opCode) return null;
  const entry = OP_FORMS[opCode];
  if (!entry || !entry.kinds.includes(kind)) return null;
  return entry.form;
}

/**
 * 本页在当前账户组能承接的操作：后端下发的 `manual === true` 且派发得到表单。
 *
 * 顺序沿用后端目录顺序（后端即排序唯一来源），前端不重排。
 */
export function supportedOpsOf(
  ledgerType: LedgerType,
  operations: readonly OpCatalogItem[]
): OpCatalogItem[] {
  if (!ledgerKindOf(ledgerType)) return [];
  return operations.filter(
    op => op.manual === true && formOfOp(ledgerType, op.code) !== null
  );
}

/**
 * 操作类型的展示分组：**主组**（后端 `group === 'primary'`，天天用）与**副组**
 * （其余：送股拆分 / 转托管 / 债券兑付 / 转换 / 定投 —— 一年几次）。
 *
 * 为什么分组而不是继续平铺：2026-12 加进「债券兑付」后证券组是 6 项、基金组也是 6 项，
 * 375px 下换三行，稀有条目与买入抢同等注意力；而它们的使用频率差两个数量级。
 * 分组只改**排布**（一条竖分隔线），不改尺寸、不改颜色 —— 用明度区分会让副组读成
 * 「禁用」，用户点一下没反应就会以为坏了。
 *
 * `ledgerType` 非证券 / 非基金，或没有任何可承接的操作（加载中 / 拉取失败 / 全被筛掉）
 * 返回 null —— 整块不渲染。
 */
export function opLayoutOf(
  ledgerType: LedgerType,
  operations: readonly OpCatalogItem[]
): OpLayout | null {
  if (!ledgerKindOf(ledgerType)) return null;
  const options = supportedOpsOf(ledgerType, operations);
  if (options.length === 0) return null;
  const toOption = (op: OpCatalogItem): OpOption => ({
    value: op.code,
    label: op.label || op.code
  });
  return {
    primary: options.filter(op => op.group === "primary").map(toOption),
    secondary: options.filter(op => op.group !== "primary").map(toOption)
  };
}

/** 操作码的中文名（页头上下文「华泰证券 · 卖出」用）；取不到就原样返回枚举值 */
export function opLabelOf(
  operations: readonly OpCatalogItem[],
  opCode: OpCode | null | undefined
): string {
  if (!opCode) return "";
  const found = operations.find(op => op.code === opCode && op.label);
  return found?.label ?? opCode;
}

/** 未实现分支的占位文案：与操作切换栏同源（同一份后端目录的 label），不另建第二张表 */
export function getFundOpLabel(
  operations: readonly OpCatalogItem[],
  opCode: OpCode | null | undefined
): string {
  return opLabelOf(operations, opCode);
}

/**
 * 当前操作码在后端可选集里还能不能用；不能就回退：
 * 该账户组默认码 → 第一个可承接的码。
 *
 * 目录为空（还没加载到 / 拉取失败）时**保留现值**：不能把待办卡预填的
 * `transfer`/`sell` 冲掉，也不该把用户刚点的清空。
 */
export function resolveOpCode(
  ledgerType: LedgerType,
  operations: readonly OpCatalogItem[],
  current: OpCode | null | undefined
): OpCode | null {
  const options = supportedOpsOf(ledgerType, operations);
  if (options.length === 0) return current ?? null;
  if (current && options.some(op => op.code === current)) return current;
  const fallback = defaultOpOf(ledgerType);
  if (fallback && options.some(op => op.code === fallback)) return fallback;
  return options[0].code;
}

/**
 * 是否「卖出类」操作：证券卖出 / 基金赎回。
 * 影响账户下拉的可选项（只留可卖出的）和是否显示「新建账户」。
 */
export function isSellLikeOf(
  ledgerType: LedgerType,
  opCode: OpCode | null | undefined
): boolean {
  if (ledgerType === "stock") return opCode === "sell";
  if (isFundLike(ledgerType)) return opCode === "fund_redeem";
  return false;
}

/**
 * DividendForm 的 `mode` 入参：现金分红 / 红利再投 / 送股拆分 / 红利税补扣共用一张表单，
 * 按操作码切子模式（split 优先于其余，与旧三元套三元的阅读顺序一致）。
 */
export function dividendModeOf(
  opCode: OpCode | null | undefined
): "split" | "dividend" | "dividend_reinvest" | "dividend_tax" {
  if (opCode === "split") return "split";
  if (opCode === "dividend_reinvest") return "dividend_reinvest";
  if (opCode === "dividend_tax") return "dividend_tax";
  return "dividend";
}

/**
 * BuyForm 实际提交的 `op_type`：
 * 配股缴款 / 新股中签缴款复用买入表单，但要记成自身操作码（字段口径与买入一致）；
 * 其余（buy / fund_subscribe / fund_drip 等）一律按买入提交。
 */
export function buyOpTypeOf(
  opCode: OpCode | null | undefined
): "buy" | "stock_rights" | "stock_ipo_allot" {
  if (opCode === "stock_rights" || opCode === "stock_ipo_allot") return opCode;
  return "buy";
}

/**
 * 「确认记账」实际走哪条提交通道。
 * 分红类（现金分红 / 红利再投 / 拆分）归 dividend，卖出 / 赎回归 sell，兑付归 bond_redeem，
 * 其余（买入 / 申购 / 定投）归 buy。
 *
 * 兑付单独一条通道而不是复用 sell：两者载荷不同（兑付给 `net_amount`，卖出给
 * `avg_price × quantity`），混用会把「到账净额」当成成交价，利息与代扣税静默丢失。
 */
export function submitOpTypeOf(
  ledgerType: LedgerType,
  opCode: OpCode | null | undefined
): SubmitOpType {
  switch (formOfOp(ledgerType, opCode)) {
    case "sell":
      return "sell";
    case "dividend":
    case "split":
    case "dividend_reinvest":
      return "dividend";
    case "bond_redeem":
      return "bond_redeem";
    // 买入 / 申购 / 定投，以及自带提交按钮的转换 / 转股 / 转托管（不走全局确认）
    default:
      return "buy";
  }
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
