/**
 * 导入向导展示/格式化 helper（#2876 增量 2）。
 * 从 useImportWizard.ts 逐字搬运的纯常量与纯函数：不依赖 Vue、不读写 ref / computed /
 * reactive、不发 API、不碰写命令与资金正确性逻辑；口径与旧实现逐字一致，本次只搬家不修行为，
 * 组件与既有 spec 经 useImportWizard 返回值继续消费同名绑定，零感知。
 */

import type { LedgerItem } from "@/api/ledger";
import { VENUE_LABELS, VENUE_OTC, venueOfAssetType } from "@/constants/market";
import { isMissingAmount } from "./cellEditLogic";
import { isFeeExplained, isRowBlocked } from "./previewPredicates";

export const fundTypeColorMap: Record<string, string> = {
  股票型: "var(--asset-cat-stock)",
  混合型: "var(--asset-cat-fund)",
  债券型: "var(--asset-cat-bond)",
  货币型: "var(--asset-cat-money-fund)",
  指数型: "var(--asset-cat-etf)",
  QDII: "var(--asset-cat-fund)",
  FOF: "var(--asset-cat-portfolio)"
};

// 类型中文标签统一走后端唯一来源 frontend/src/constants/assetType（getTypeLabel），不再在此私藏副本（#1171 枚举一致性）。

// 品种 → 颜色：真相源是 `--asset-cat-*`（#1602）。此处曾用 `--palette-*` 装饰色表达品种
// （stock 用 muted-blue、fund 用 rose-taupe……），与 getLedgerColor 的 `--asset-cat-*` 并存，
// 导致「同一个股票」在导入向导是蓝灰、在自选 / 买卖表单是紫 —— 这正是 colors.css 里
// 「业务代码禁止再借用 --palette-* 装饰色表达品种」要拦的情形，本处属 #1604 漏改。
// cash / static 在 12 槽位里无同名槽位：现金取货币基金（同属现金管理工具）、static 回退中性色。
export const typeColorMap: Record<string, string> = {
  stock: "var(--asset-cat-stock)",
  fund: "var(--asset-cat-fund)",
  bond: "var(--asset-cat-bond)",
  etf: "var(--asset-cat-etf)",
  crypto: "var(--asset-cat-crypto)",
  saving: "var(--asset-cat-saving)",
  cash: "var(--asset-cat-money-fund)",
  static: "var(--color-neutral)"
};

export const ledgerTypeMap: Record<string, string> = {
  stock: "股票账户",
  fund: "基金账户",
  bank: "银行账户",
  cash: "现金账户",
  general: "综合账户",
  family: "家庭账户"
};

/**
 * 交易场所（venue）的展示与可编辑判据（#1662 / D165）。
 *
 * 场所决定落库形态（场外裸码 `160222` / 场内带前缀 `SZ160222`），所以它既是一个
 * 展示字段，也是一个**可被用户改写的事实** —— 只有预览页能表达「这笔在场内买」。
 * 判据放这里而不是塞进 SFC：`vitest` 是 node 环境、挂载 .vue 会拖起 element-plus，
 * 与 `importResultModel` 同套路——能算的都抽成纯函数才测得到。
 */
/** 场所未知时的占位：AI 识别无来源、解析器也没声明的行。 */
export const VENUE_UNKNOWN_LABEL = "—";

/**
 * 场所 → 中文标签，未知落占位。
 *
 * 标签表**不在这里再抄一份**：唯一来源是 `@/constants/market` 的 `VENUE_LABELS`
 * （`getVenueLabel` 对未知值原样回显，而预览页要的是「—」这个明确占位，
 * 故此处直接查表而不是调 `getVenueLabel`）。
 */
export function venueLabelOf(venue?: string | null): string {
  return VENUE_LABELS[venue || ""] || VENUE_UNKNOWN_LABEL;
}

/**
 * 场所是否允许用户切换 —— 只对**场内外两栖**的品种开放。
 *
 * `stock` / `etf` / `bond` 只可能场内撮合，给出「场外」选项等于让用户造一笔不可能
 * 发生的交易；真正两栖的只有场外公募（含 LOF：场外申赎 + 场内买卖 + 转托管）与
 * 场内货基（`money_fund` 既能在券商买也能在基金平台申购）。
 */
export function isVenuePickable(assetType?: string | null): boolean {
  // 判据复用既有「品种 → 缺省场所」表，不另列一遍 fund/money_fund：
  // 缺省落场外 = 该品种天然存在场外形态 = 场内外两栖。表变了这里自动跟上。
  return venueOfAssetType(assetType) === VENUE_OTC;
}

/**
 * 品种纠正入口（预览页提交前，用户手动纠错用）。
 *
 * 背景：沪市 ETF 与场外开放式基金共用「5」开头（如 519732 交银双息平衡），后端
 * `is_etf_code` 按代码段判 ETF 时存在固有误判风险。导入预览页的 type 由后端反查
 * 决定、此前只读；一旦判错，用户只能删行重导。这里给 ETF 行一枚可点下拉，允许
 * 就地纠成场外基金（fund），提交阶段后端 `commit_from_preview` 采信前端 type/venue
 * 并按 venue 把 `SH519732` 归一成裸码 `519732`（见 orchestrator_parse._build_import_data）。
 *
 * 只开放给 ETF 一行：ETF 是「按代码段判场内」唯一可能误伤场外基金的品种，且改完
 * type=fund 后场所徽标随即出现（isVenuePickable 为真），用户可继续确认场所。
 * 不放开 stock/bond 等：它们由名录/代码段唯一确定，给下拉等于让用户造不存在的交易。
 */
export const TYPE_CORRECTION_OPTIONS: ReadonlyArray<{
  value: string;
  label: string;
}> = [
  { value: "etf", label: "ETF（场内）" },
  { value: "fund", label: "基金（场外）" }
];

export function hasTypeCorrection(assetType?: string | null): boolean {
  return assetType === "etf";
}

/** 纠正品种后同步到的场所：复用「品种 → 缺省场所」唯一真相源，不另写一份。 */
export function correctedVenueOfType(assetType: string): string {
  return venueOfAssetType(assetType);
}

/** 导入格式目录（唯一清单；顺序即无账户类型约束时的下拉顺序）。 */
export interface ImportModeOption {
  label: string;
  value: string;
  logo: string;
}

export const IMPORT_MODES: ImportModeOption[] = [
  { label: "股票标准模板", value: "standard_stock", logo: "/logos/stock.svg" },
  { label: "同花顺交割单", value: "ths", logo: "/logos/tonghuashun.svg" },
  {
    label: "招商证券交割单",
    value: "cms_stock",
    logo: "/logos/stock.svg"
  },
  {
    label: "基金标准模板",
    value: "standard_fund",
    logo: "/logos/standard.svg"
  },
  {
    label: "天天基金",
    value: "tiantian_fund",
    logo: "/logos/tiantianjijin.svg"
  },
  { label: "支付宝（PDF）", value: "alipay_pdf", logo: "/logos/alipay.svg" },
  { label: "支付宝", value: "alipay_fund", logo: "/logos/alipay.svg" },
  {
    label: "腾讯理财通",
    value: "licaitong_fund",
    logo: "/logos/tencentwm.svg"
  }
];

/**
 * 模板族（软联动）：只决定预选与排序，不拦截跨类型选择。
 * - 股票账户 → 股票模板族；
 * - 基金 / 现金 / 银行账户 → 基金模板族（银行账户可承载存款、理财、基金）；
 * - 其余（综合/未知）→ null（无类型约束）。
 */
export function getTemplateGroupForLedger(
  ledgerType?: string | null
): "stock" | "fund" | null {
  if (ledgerType === "stock") return "stock";
  if (ledgerType === "fund" || ledgerType === "cash" || ledgerType === "bank")
    return "fund";
  return null;
}

const STOCK_TEMPLATE_VALUES = new Set(["standard_stock", "ths", "cms_stock"]);
const FUND_TEMPLATE_VALUES = new Set([
  "standard_fund",
  "tiantian_fund",
  "alipay_fund",
  "alipay_pdf",
  "licaitong_fund"
]);

/** 模板与账户类型是否匹配；无类型约束的账户对全部模板返回 true。 */
export function isModeCompatibleWithLedger(
  mode: string,
  ledgerType?: string | null
): boolean {
  const group = getTemplateGroupForLedger(ledgerType);
  if (!group) return true;
  return group === "stock"
    ? STOCK_TEMPLATE_VALUES.has(mode)
    : FUND_TEMPLATE_VALUES.has(mode);
}

/**
 * 模板下拉的选项顺序：与账户类型匹配的排前面，其余留在后面（软联动，不隐藏）。
 * 无类型约束时保持目录原顺序。
 */
export function getModeOptionsForLedger(
  ledgerType?: string | null
): ImportModeOption[] {
  if (!getTemplateGroupForLedger(ledgerType)) return [...IMPORT_MODES];
  return [
    ...IMPORT_MODES.filter(m =>
      isModeCompatibleWithLedger(m.value, ledgerType)
    ),
    ...IMPORT_MODES.filter(
      m => !isModeCompatibleWithLedger(m.value, ledgerType)
    )
  ];
}

export function getTemplateKeyForLedger(ledger: LedgerItem | null): string {
  if (!ledger) return "";
  switch (ledger.ledger_type) {
    case "stock":
      return "standard_stock";
    case "fund":
    case "cash":
    case "bank":
      return "standard_fund";
    default:
      return "";
  }
}

/** 导入完成主落点：目标账户的账本详情；缺账户时返回 null，由调用方兜底流水页。 */
export function ledgerDetailLocation(ledgerId?: number | null) {
  if (ledgerId == null) return null;
  return { name: "LedgerDetail", params: { id: String(ledgerId) } };
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / (1024 * 1024)).toFixed(2) + " MB";
}

export function getFundTypeColor(typeName: string): string {
  return fundTypeColorMap[typeName] || "var(--palette-stone-gray)";
}

export function getTypeColor(type: string): string {
  return typeColorMap[type] || "var(--palette-stone-gray)";
}

export function addRowKeys<T extends object>(data: T[]) {
  return data.map((item, idx) => ({ ...item, _rowKey: `row_${idx}` }));
}

export function getRowClassName({ row }: { row: unknown }) {
  // el-table 的 DefaultRow 与本仓 PreviewRow 无交集，只在这个边界断言一次。
  const r = row as import("./previewRow").PreviewRow;
  if (r.is_duplicate) return "row-duplicate";
  if (r.error || isRowBlocked(r)) return "row-blocked";
  return "";
}

export function getCellClassName({
  row,
  column
}: {
  row: unknown;
  column: { property?: string };
}) {
  const r = row as import("./previewRow").PreviewRow;
  const prop = column.property;
  if (prop === "quantity" && isRowBlocked(r) && !r.is_duplicate && !r.error)
    return "cell-blocked";
  if (prop === "price" && isRowBlocked(r) && !r.is_duplicate && !r.error)
    return "cell-blocked";
  // cell-missing 随手续费列退场改挂金额列（#1790 列收敛，理由见 #1790 取舍说明）
  if (prop === "amount" && isMissingAmount(r)) return "cell-missing";
  // 差额被手续费解释：金额列给淡黄底提示。列收敛（#1790）下不新增手续费列，
  // 解释线索改由金额列底色 + 该格 tooltip 承载（见 PreviewTable 的 amount slot）。
  if (prop === "amount" && isFeeExplained(r)) return "cell-fee";
  return "";
}

export function getCategoryDesc(key: string): string {
  const map: Record<string, string> = {
    error: "解析错误，无法在面板内修正",
    missingCode: "系统无法识别以下证券代码",
    missingQtyPrice: "数量或价格缺失",
    mismatch: "金额与数量×价格不符，且差额超过手续费"
  };
  return map[key] || "";
}

/**
 * 分区条数 tag 的颜色档：按**问题性质**定档，不比条数。
 *
 * 旧实现按条数分档（>200 danger / >50 warning / >10 info / 其余 success），于是
 * 「代码未匹配 5 条」被染成 success 绿——把「有问题、需处理」显示成「通过」。
 * 条数只说明规模，不说明性质；5 条匹配失败和 500 条一样不可导入。
 *
 * 现口径与状态列三态同源：阻断（不可导入）= danger，可导入但需留意 = warning。
 */
export function getCategoryTagType(
  key: string
): "danger" | "warning" | "success" | "info" {
  if (key === "error" || key === "missingQtyPrice") return "danger";
  if (key === "missingCode" || key === "mismatch") return "warning";
  return "info";
}
