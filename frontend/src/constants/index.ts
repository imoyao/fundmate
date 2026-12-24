// src/constants/index.ts
// 全局业务常量，与后端 app/core/constants.py 保持一致

/** 持仓数据来源枚举值（与后端 app.core.constants.PositionSource 对齐）。
 * 注意：中文 label 不在此处手抄，统一从 GET /api/utils/enums 的 position_source 下发，
 * 前端用 useEnumLabels 获取，避免前后端各维护一套导致漂移。 */
export const POSITION_SOURCE = {
  MANUAL: "manual",
  E_ACCOUNT: "e_account_holding",
  BROKER_TIANTIAN: "tiantian_fund",
  BROKER_THS: "ths_stock",
  BROKER_CMS: "cms_stock",
  BROKER_STD_FUND: "standard_fund",
  BROKER_STD_STOCK: "standard_stock",
  BROKER_ALIPAY: "alipay_fund",
  BROKER_ALIPAY_PDF: "alipay_pdf",
  BROKER_LICAITONG: "licaitong_fund",
  BROKER_STD_TEMPLATE: "standard_template",
  AI_TXN: "ai_txn",
  AI_HOLDING: "ai_holding",
  EXPLORE: "explore"
} as const;

/**
 * 账户类型（渠道分组）选项：创建账户时选择「渠道分组」，
 * 后端按 channel_category 派生 ledger_type。value 与 CHANNEL_CATEGORY_LABELS 对齐。
 */
export const LEDGER_TYPE_OPTIONS = [
  { value: "bank", label: "银行" },
  { value: "securities", label: "证券" },
  { value: "fund_platform", label: "基金" },
  { value: "insurance", label: "保险" },
  { value: "futures", label: "期货" },
  { value: "other", label: "其他" }
] as const;

export const LEDGER_TYPE_LABELS: Record<string, string> = {
  bank: "银行账户",
  stock: "证券账户",
  fund: "基金",
  property: "实物资产"
};

/** 渠道分组中文标签（用户可见分组，对应后端 Ledger.channel_category） */
export const CHANNEL_CATEGORY_LABELS: Record<string, string> = {
  bank: "银行",
  securities: "证券",
  fund_platform: "基金",
  insurance: "保险",
  futures: "期货",
  other: "其他"
};

/** 渠道分组标签：命中单一真相源则返回，否则原样返回（兼容未知分组） */
export function getChannelCategoryLabel(key: string): string {
  return CHANNEL_CATEGORY_LABELS[key] ?? key;
}

/** 五笔钱配置目标 */
export const ALLOCATION_OPTIONS = [
  { value: "liquid", label: "活钱" },
  { value: "stable", label: "稳健底仓" },
  { value: "longterm", label: "长期增值" },
  { value: "speculative", label: "高风险博弈" },
  { value: "security", label: "保险保障" }
] as const;

export const ALLOCATION_LABELS: Record<string, string> = {
  liquid: "活钱",
  stable: "稳健底仓",
  longterm: "长期增值",
  speculative: "高风险博弈",
  security: "保险保障"
};

/** 账户类型单字缩写（**内部计算口径键**，仅当拿不到 channel_category 时兜底）。
 *  ⚠️ 展示请优先用下方 CHANNEL_CATEGORY_SHORT：后端模型注释与设计文档 §2.3 都写明
 *  「账户列表分组、类型标签、排序、筛选一律只读 channel_category，绝不读 ledger_type」。
 *  2026-10-28 事故：微众银行(ledger_type=bank) 在「银行」组里挂着「基」徽标；同名渠道的
 *  fund 类型幽灵账户则显示「基」——两个字段各说各话，用户无法理解也无法修正。 */
export const LEDGER_TYPE_SHORT: Record<string, string> = {
  bank: "银",
  stock: "股",
  fund: "基",
  property: "物",
  deleted: "已删"
};

/** 渠道类别单字缩写（用户可见的类型标签，对应后端 Ledger.channel_category）。
 *  与 LEDGER_TYPE_SHORT 值域不同：这里是「这个账户开在哪类渠道」，不是「账户装什么资产」。
 *  例：券商账户 channel_category=securities → 股；用户日常按「装什么」认账户，
 *  写「证」会被读成与首页「股票」不同的东西（2026-11-06 用户拍板，D91）。 */
export const CHANNEL_CATEGORY_SHORT: Record<string, string> = {
  bank: "银",
  securities: "股",
  fund_platform: "基",
  insurance: "保",
  futures: "期",
  other: "其"
};

/** 资产大类标签（与后端 app/core/asset_types.py ASSET_CATEGORY_LABELS 对齐）。
 * 注意：bank_wealth / advisory / trust / private_fund / wealth_insurance 五个键
 * 仅用于「存量明细标签回退」，不再是大类选项（#1354 已收敛到投资理财），
 * 新建记录禁止再写入这五个 major_category，细分走 minor_category。 */
export const MAJOR_CATEGORY_LABELS: Record<string, string> = {
  cash: "流动资金",
  fixed: "固定资产",
  investment: "投资理财",
  receivable: "应收款",
  liability: "负债",
  insurance: "保险项目",
  bank_wealth: "银行理财",
  advisory: "投顾",
  trust: "信托",
  private_fund: "私募",
  wealth_insurance: "理财型保险"
};

/** 可选的大类（6 个主类）。盘点页标签栏与录入表单的下拉都以它为准。
 * label 从 MAJOR_CATEGORY_LABELS 派生，避免两处重复维护导致漂移（#1355 AI review）。 */
const MAJOR_CATEGORY_ORDER = [
  "investment",
  "cash",
  "fixed",
  "liability",
  "receivable",
  "insurance"
] as const;

export const MAJOR_CATEGORY_OPTIONS = MAJOR_CATEGORY_ORDER.map(value => ({
  value,
  label: MAJOR_CATEGORY_LABELS[value]
}));

/** 投资理财下的细分子类（写 minor_category；与后端 INVESTMENT_MINOR_CATEGORIES 对齐） */
export const INVESTMENT_MINOR_CATEGORIES = [
  { value: "bank_wealth", label: "银行理财" },
  { value: "advisory", label: "投顾" },
  { value: "trust", label: "信托" },
  { value: "private_fund", label: "私募" },
  { value: "wealth_insurance", label: "理财型保险" }
] as const;

/** 历史细分大类（曾作为平级 major_category，#1354 收敛后为存量兼容的查询键）。
 * 与 INVESTMENT_MINOR_CATEGORIES 的值当前相同但语义不同：此处是「查询口径的
 * major_category 取值」，后者是「写入口径的 minor_category 取值」，故单独维护，
 * 避免 minor 维度新增非历史 major 的细分类时两维耦合出错（#1355 AI review）。 */
export const INVESTMENT_LEGACY_MAJOR_KEYS = [
  "bank_wealth",
  "advisory",
  "trust",
  "private_fund",
  "wealth_insurance"
] as const;

/** 「投资理财」在查询口径下包含的全部 major_category（含历史细分类），
 * 逗号分隔直接传给后端 major_category 多值过滤（#1354）。 */
export const INVESTMENT_MAJOR_KEYS = [
  "investment",
  ...INVESTMENT_LEGACY_MAJOR_KEYS
].join(",");

export function majorCategoryLabel(key: string): string {
  return MAJOR_CATEGORY_LABELS[key] ?? key;
}

/** 交易类型标签（全站唯一来源，与后端 `core/constants.py:OP_TYPE_LABEL` 逐码对齐）
 *
 * `dividend_cash` 必须给中文：历史导入写 `dividend`、新链路写 `dividend_cash`，
 * 真机两码并存（开发库实测 69 + 33 笔）。`txnTypeLabel` 的兜底是**原值**，
 * 漏一个码就会在表格里看见英文 `dividend_cash`。
 *
 * 2026-11-07 补齐后端已有的 4 个码（`dividend_tax` / `bond_redeem` / `tax` / `other`）：
 * 对账中心的「数据缺失」「缺账本流水」列表会把 `txn_type` 直出，此前页面上出现
 * `dividend_tax`、`bond_redeem` 这类英文原值（见用户三张截图）。补齐在**此处**而不是
 * 在对账组件里另建一份映射，避免同一枚举两套中文、各自漂移。
 */
/** 分红方式（编辑交易弹窗的唯一类型来源）。
 *
 * 只在 `txn_type='dividend'` 的基金 / 货基分红行开放切换；`dividend_cash` 暂不开放
 * （后端 `dividend_service` 的统计集合不含它，允许切换会造出「已再投但统计不认」）。
 */
export type DividendMode = "cash" | "reinvest";

export const DIVIDEND_MODE_LABELS: Record<DividendMode, string> = {
  cash: "现金分红",
  reinvest: "红利再投资"
};

export const TXN_TYPE_LABELS: Record<string, string> = {
  buy: "买入",
  sell: "卖出",
  dividend: "分红",
  dividend_cash: "分红",
  dividend_tax: "红利税扣款",
  bond_redeem: "债券兑付",
  tax: "扣税",
  deposit: "存入",
  withdraw: "取出",
  split: "送股/拆分",
  dividend_reinvest: "红利再投资",
  other: "其他类型"
};

export function txnTypeLabel(type: string): string {
  return TXN_TYPE_LABELS[type] ?? type;
}

/** 买卖成交字段标签（全站唯一来源）：同一件事只允许一个叫法。
 *
 * 与 TXN_TYPE_LABELS 同一纪律——一处改、多处漂移的教训。此前同一字段
 * 各页各写各的：份额叫过「这笔的份额 / 卖出份额 / 卖出数量」、价格叫过
 * 「成交单价 / 买入价格 / 卖出价格」、费用叫过「卖出费用 / 手续费(元)」，
 * 用户在对账补录、快速记账、编辑交易三个入口看到的叫法对不上。
 *
 * 边界：只覆盖「买卖成交」这一层语义。页面专属语境不受本表约束——
 * 编辑弹窗的只读净值（净值(元)）、卖出预估金额、set 口径的成本单价
 * 都不是成交字段，不得套用本表。 */
export const TRADE_FIELD_LABELS = {
  tradeDate: "交易日期",
  quantity: "成交数量",
  price: "成交价格",
  fee: "手续费",
  notes: "备注"
} as const;

/** 对账差异类型标签（quantity/cost/cash/orphan）
 *
 * 单一来源：对账中心（`reconcile-workbench/utils/discFormat.ts`）与全局差异提醒
 * （`components/DiscrepancyBanner`）都要用这张表。此前各自维护一份，类型一旦新增
 * 就会一边有中文、一边露出英文原值（`map[t] || t` 的兜底），用户看到的是两种语言。
 */
export const DISCREPANCY_TYPE_LABELS: Record<string, string> = {
  quantity: "数量",
  cost: "成本",
  cash: "资金",
  orphan: "孤儿",
  // #3125：持仓缺快照锚点时的差异。与 quantity 分开是因为它表达「口径缺前提」，
  // 不是「数据错」——漏了这张表，界面会直接露出英文枚举。
  no_anchor: "无基准"
};

export function discrepancyTypeLabel(type: string): string {
  return DISCREPANCY_TYPE_LABELS[type] ?? type;
}

/**
 * 五笔钱配置目标 → 颜色令牌（桑基图 / 分布图 / 首页「心理账户」共用，唯一来源）。
 *
 * 用 CSS 变量而不是 hex：暗色主题与「调整档位色」只需改 `style/colors.css` 一处。
 * 本表取代了原先的 `ALLOCATION_COLORS`（hex 硬编码，全仓零消费方）——
 * 两份取值表并存必然漂移，而漂移的表现是「同一个『长期增值』在两个页面是两个颜色」。
 */
export const ALLOCATION_COLOR_VARS: Record<string, string> = {
  liquid: "var(--sankey-liquid)",
  stable: "var(--sankey-stable)",
  longterm: "var(--sankey-longterm)",
  speculative: "var(--sankey-speculative)",
  security: "var(--sankey-security)"
};

/** 工具函数 */
export function getLedgerTypeLabel(type: string): string {
  return LEDGER_TYPE_LABELS[type] ?? type;
}

export function getAllocationLabel(alloc: string): string {
  return ALLOCATION_LABELS[alloc] ?? (alloc || "未配置");
}

export type AllocationType =
  "liquid" | "stable" | "longterm" | "speculative" | "security";

/** 温度指标数据来源 -> 中文显示名（单一真相源，避免页面手抄拼音/英文）。
 * 与后端温度计数据来源的 source 取值对齐（韭圈儿/且慢/东财等）。 */
export const TEMP_SOURCE_LABELS: Record<string, string> = {
  jiucaishuo_fear: "韭圈儿",
  jiucaishuo_medium: "韭圈儿",
  jiucaishuo_industry: "韭圈儿",
  qieman: "且慢",
  youzhiyouxing: "有知有行",
  jisilu_cb: "集思录",
  jisilu_indicator: "集思录",
  eastmoney_volume: "东财",
  eastmoney: "东财",
  self_calc: "自算",
  fulai: "富来智投",
  default: ""
};

/** 温度来源中文标签：命中单一真相源则返回，否则原样返回（兼容未知来源） */
export function tempSourceLabel(source?: string): string {
  if (!source) return "";
  return TEMP_SOURCE_LABELS[source] ?? source;
}
