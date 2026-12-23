/**
 * 自选页「品类视图统一表」模板（#4022）。
 *
 * 设计文档：`docs/spec/watchlist-category-views.md`。
 *
 * ## 为什么需要它
 *
 * 品类视图（类型筛选命中单一 `asset_type`）此前只按 `appliesTo` 裁剪列集，
 * 仍沿用混合视图的通用列 + 零散品类列，没有「该品类默认看什么、按什么顺序看」。
 * 本文件为每个品类声明：
 * - `columns`：默认可见列（顺序即默认列序，非拖拽列 product/_actions 由列定义锚定）；
 * - `reserved`：预留卡槽（**只登记、不渲染、不占宽度**，不进入 columnDefs，
 *   因此不影响列宽预算与列设置分组守卫）。
 *
 * ## 优先级（与 useWatchlistColumnVisibility 一致）
 *
 * `用户 hidden > 用户 shown > 用户拖拽 order > 品类模板 > 列定义默认值`。
 * 混合视图（`category == null`）口径完全不变，仍看 `scope === "mixed"` 与
 * `defaultHidden`；`BUDGET = 1088px` 不受本文件影响。
 */
import type { ColumnDef } from "./columnDefs";

/** 预留卡槽：只登记后续要补的数据与来源，不渲染、不占宽度 */
export interface ReservedCategorySlot {
  key: string;
  label: string;
  /** 数据来源 / 口径说明（后续补数据时照此接入） */
  source: string;
}

export interface CategoryViewTemplate {
  /** 默认可见列（顺序即默认列序） */
  columns: string[];
  /** 预留卡槽（只登记，不渲染） */
  reserved?: ReservedCategorySlot[];
}

/** 可交易品类的基础模板（与混合视图默认列集一致，不含混合视图之外的列） */
const TRADABLE_VIEW_COLUMNS = [
  "product",
  "day_pnl",
  "yesterday_pnl",
  "current_price",
  "trend",
  "holding_quantity",
  "position_market_value",
  "holding_pnl"
];

export const CATEGORY_VIEW_TEMPLATES: Record<string, CategoryViewTemplate> = {
  manager: {
    columns: [
      "product",
      "manager_score",
      "manager_tenure",
      "manager_annualized",
      "manager_scale",
      "manager_best_return",
      "manager_representative",
      "manager_company"
    ],
    reserved: [
      {
        key: "manager_risk_metrics",
        label: "风险指标",
        source:
          "manager_score(provider='ttfund').payload_json.risk_metrics（1/3/5 年回撤 / 夏普 / 波动率）"
      },
      {
        key: "manager_style",
        label: "投资风格",
        source: "经理风格标签（待接入风格库）"
      }
    ]
  },
  fund: {
    columns: [
      "product",
      "fund_manager",
      "fund_return_1y",
      "fund_return_3y",
      "fund_annualized_3y",
      "fund_max_drawdown",
      "fund_scale",
      "fund_type",
      "fund_company"
    ],
    reserved: [
      {
        key: "fund_peer_rank",
        label: "同类排名",
        source: "fund_risk_ranking 同类分位（需列表批量化）"
      },
      {
        key: "fund_manager_tenure_return",
        label: "经理任期年化",
        source: "fund_tenure_returns（按现任经理任期聚合）"
      }
    ]
  },
  bond: {
    columns: [
      "product",
      "bond_price",
      "bond_double_low",
      "bond_premium_rate",
      "bond_convert_value",
      "bond_redeem",
      "bond_ytm",
      "bond_rating",
      "bond_remain_size",
      "bond_stock_name"
    ],
    reserved: [
      {
        key: "bond_put_price",
        label: "回售价",
        source:
          "convertible_bond_terms.put_convert_price（已有列，待确认展示价值）"
      }
    ]
  },
  portfolio: {
    columns: [
      "product",
      "return_1m",
      "return_1y",
      "return_ytd",
      "max_drawdown",
      "excess_return",
      "advisor_holding_count",
      "advisor_concentration",
      "advisor_allocation_label",
      "advisor_product_type"
    ]
  },
  index: {
    columns: [
      "product",
      "current_price",
      "day_pnl",
      "yesterday_pnl",
      "index_pe",
      "index_dividend_yield",
      "links"
    ]
  },
  stock: {
    columns: [...TRADABLE_VIEW_COLUMNS, "main_inflow"],
    reserved: [
      {
        key: "stock_valuation",
        label: "估值",
        source: "个股 PE/PB（需新数据源）"
      }
    ]
  },
  etf: {
    columns: [...TRADABLE_VIEW_COLUMNS, "main_inflow"]
  },
  crypto: { columns: TRADABLE_VIEW_COLUMNS },
  reverse_repo: { columns: TRADABLE_VIEW_COLUMNS },
  money_fund: { columns: TRADABLE_VIEW_COLUMNS }
};

/** 取品类模板（未知品类 / 混合视图返回 null，调用方回退到既有 appliesTo 口径） */
export function getCategoryTemplate(
  category: string | null | undefined
): CategoryViewTemplate | null {
  if (!category) return null;
  return CATEGORY_VIEW_TEMPLATES[category] ?? null;
}

/** 列是否属于当前品类模板的默认可见集 */
export function isInCategoryTemplate(
  category: string | null | undefined,
  key: string
): boolean {
  const tpl = getCategoryTemplate(category);
  return tpl ? tpl.columns.includes(key) : false;
}

/**
 * 按品类模板重排**可拖拽列**的顺序（纯函数）。
 *
 * - 非拖拽列（固定列 product / _actions / 内置列）保持原锚点位置不动；
 * - 模板列按 `columns` 顺序排在前，其余可拖拽列保持 `defs` 原序补在后；
 * - 结果与 `defs` 等长、每个 key 恰好出现一次（不重复、不丢列）。
 *
 * 用户显式拖拽顺序由 `rebuildColumnOrder` 在其后覆盖（优先级见文件头）。
 */
export function applyCategoryTemplateOrder(
  defs: ColumnDef[],
  category: string | null | undefined
): ColumnDef[] {
  const tpl = getCategoryTemplate(category);
  if (!tpl) return defs;
  const byKey = new Map(defs.map(d => [d.key, d]));
  const queue: ColumnDef[] = [];
  const placed = new Set<string>();
  for (const key of tpl.columns) {
    const def = byKey.get(key);
    if (!def || !def.draggable || placed.has(key)) continue;
    placed.add(key);
    queue.push(def);
  }
  for (const def of defs) {
    if (def.draggable && !placed.has(def.key)) {
      placed.add(def.key);
      queue.push(def);
    }
  }
  let next = 0;
  return defs.map(d => (d.draggable ? queue[next++] : d));
}
