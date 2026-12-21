import type { WatchlistItem } from "@/api/watchlist";
import type { DayPnlResult } from "@/views/asset/watchlist/dayPnl";
import { formatFundFlowAmount } from "@/utils/fundFlowFormat";

/**
 * 抽屉「品类信息矩阵」的取数口径。
 *
 * 全部字段来自自选列表接口已下发的数据（`services/watchlist_display/fields.py`
 * 的 bond / index / fund-drawdown / advisor 四组 enrich），这里只做格式化，
 * 不新增请求、不重算口径。缺失一律给 `—`，由调用方按分区决定是否整块不渲染。
 */

export interface KpiItem {
  label: string;
  value: string;
  sub?: string;
  tone?: "rise" | "fall" | "neutral";
}

export interface PartitionFact {
  label: string;
  value: string;
  note?: string;
  /** 方向色：涨红跌绿（资金流净流入 / 净流出同口径） */
  tone?: "rise" | "fall" | "neutral";
}

export interface Partition {
  title: string;
  facts: PartitionFact[];
}

/** 抽屉从页面注入的派生值：只放无法从 item 单独取到的口径 */
export interface PartitionExtras {
  /** 当日盈亏，来自 dayPnl.ts 的唯一取数口 `todayEstimateOf` */
  todayEstimate?: DayPnlResult | null;
}

function num(
  value: number | null | undefined,
  digits = 2,
  suffix = ""
): string {
  return value == null ? "—" : `${Number(value).toFixed(digits)}${suffix}`;
}

function pct(value: number | null | undefined, digits = 2): string {
  return value == null ? "—" : `${Number(value).toFixed(digits)}%`;
}

/** 收益率类才带正号；市盈率 / 股息率 / 溢价率是无方向的口径，不加 + */
function signedPct(value: number | null | undefined, digits = 2): string {
  if (value == null) return "—";
  return `${value > 0 ? "+" : ""}${Number(value).toFixed(digits)}%`;
}

function moneySigned(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return "—";
  const sign = value > 0 ? "+" : value < 0 ? "-" : "";
  return `${sign}¥${Math.abs(value).toFixed(2)}`;
}

function toneOfNumber(value: number | null | undefined): PartitionFact["tone"] {
  if (value == null || !Number.isFinite(value)) return "neutral";
  if (value > 0) return "rise";
  if (value < 0) return "fall";
  return "neutral";
}

/** 今日与资金面：今日估算走 dayPnl.ts，资金流走东财写回的 row 字段，两者都不重算 */
function todayFlowPartition(
  item: WatchlistItem,
  extras?: PartitionExtras
): Partition | null {
  const today = extras?.todayEstimate ?? null;
  const statusNote =
    today?.status === "estimated"
      ? " · 估"
      : today?.status === "confirmed"
        ? " · 已确认"
        : "";
  return compact("今日与资金面", [
    {
      label: "今日估算",
      value: today?.value == null ? "—" : moneySigned(today.value),
      note:
        today?.ratio == null
          ? undefined
          : `${signedPct(today.ratio)}${statusNote}`,
      tone: toneOfNumber(today?.value)
    },
    { label: "所属板块", value: text(item.sector) },
    {
      label: "主力净流入",
      value: formatFundFlowAmount(item.main_inflow),
      tone: toneOfNumber(item.main_inflow)
    }
  ]);
}

function text(value: string | null | undefined): string {
  return value || "—";
}

/**
 * 基金「类型」的展示口径：优先基金小类 `fund_type`（funds 名录的 `fund_types.name`，
 * 如「混合型-偏股」「指数型-股票」）。
 *
 * 回退时**不回落资产大类「基金」**——那正是用户反馈的「类型又写个基金」，零信息；
 * 品类胶囊已经写在抽屉头部了。`money_fund` 的「货币基金」是有效信息，照常保留。
 */
function fundTypeText(item: WatchlistItem): string {
  if (item.fund_type) return item.fund_type;
  const label = item.type_label;
  return label && label !== "基金" ? label : "—";
}

function toneOf(value: number | null | undefined): KpiItem["tone"] {
  if (value == null) return "neutral";
  if (value > 0) return "rise";
  if (value < 0) return "fall";
  return "neutral";
}

export function hasHolding(item: WatchlistItem | null): boolean {
  if (!item) return false;
  return item.holding_quantity != null && item.holding_quantity !== 0;
}

function compact(title: string, facts: PartitionFact[]): Partition | null {
  return facts.some(fact => fact.value !== "—") ? { title, facts } : null;
}

function linkedNames(item: WatchlistItem): string | undefined {
  const names = (item.links ?? [])
    .map(link => link.name)
    .filter((name): name is string => !!name);
  return names.length ? names.join("、") : undefined;
}

/**
 * 无持仓品类（指数 / 组合 / 未持仓的可转债）用该品类最关键的两个数占 KPI 位。
 * 可持有且有持仓的品类返回 null，由 `QuickViewHoldingSection` 渲染收益与市值。
 */
export function kpiOf(item: WatchlistItem | null): {
  title: string;
  items: KpiItem[];
} | null {
  if (!item) return null;
  const type = (item.asset_type ?? "").toLowerCase();

  if (type === "index") {
    return {
      title: "估值",
      items: [
        {
          label: "市盈率",
          value: num(item.index_pe),
          sub: `市盈率 2 · ${num(item.index_pe_2)}`
        },
        {
          label: "股息率",
          value: pct(item.index_dividend_yield),
          sub: `估值日 ${text(item.index_valuation_date)}`
        }
      ]
    };
  }

  if (type === "portfolio") {
    return {
      title: "业绩",
      items: [
        {
          label: "近半年收益",
          value: signedPct(item.return_6m),
          sub: `近 1 季度 ${signedPct(item.return_1q)}`,
          tone: toneOf(item.return_6m)
        },
        {
          label: "年化波动率",
          value: pct(item.volatility),
          sub: `夏普比率 ${num(item.sharpe_ratio)}`
        }
      ]
    };
  }

  if (type === "bond" && !hasHolding(item)) {
    return {
      title: "转债估值",
      items: [
        {
          label: "转股溢价率",
          value: pct(item.bond_premium_rate),
          sub: `转股价值 ${num(item.bond_convert_value)}`
        },
        {
          label: "到期税前收益",
          value: pct(item.bond_ytm),
          sub: `剩余规模 ${num(item.bond_remain_size)} 亿`
        }
      ]
    };
  }

  return null;
}

/** 按品类给分区；整块无值的分区不渲染，避免「空框撑高」。 */
export function partitionsOf(
  item: WatchlistItem | null,
  extras?: PartitionExtras
): Partition[] {
  if (!item) return [];
  const type = (item.asset_type ?? "").toLowerCase();
  const result: (Partition | null)[] = [];

  if (type === "bond") {
    result.push(
      compact("转债条款", [
        { label: "转股价", value: num(item.bond_convert_price) },
        { label: "转股价值", value: num(item.bond_convert_value) },
        { label: "转股溢价率", value: pct(item.bond_premium_rate) },
        { label: "信用评级", value: text(item.bond_rating) },
        { label: "到期日", value: text(item.bond_maturity_date) },
        { label: "到期税前收益", value: pct(item.bond_ytm) },
        { label: "剩余规模", value: num(item.bond_remain_size, 2, " 亿") }
      ]),
      compact("强赎", [
        { label: "触发价", value: num(item.bond_force_redeem_price) },
        { label: "状态", value: text(item.bond_redeem_status) },
        {
          label: "已计天数",
          value:
            item.bond_redeem_count == null || item.bond_redeem_required == null
              ? "—"
              : `${item.bond_redeem_count} / ${item.bond_redeem_required}`
        }
      ]),
      compact("下修与正股", [
        { label: "下修次数", value: num(item.bond_adjust_count, 0) },
        { label: "最近下修日", value: text(item.bond_last_adjust_date) },
        { label: "下修底价", value: num(item.bond_adjust_floor_price) },
        { label: "正股名称", value: text(item.bond_stock_name) },
        { label: "正股 PB", value: num(item.bond_stock_pb) }
      ])
    );
    if (hasHolding(item)) result.push(todayFlowPartition(item, extras));
  }

  if (type === "index") {
    result.push(
      compact("估值", [
        { label: "估值日", value: text(item.index_valuation_date) },
        { label: "市盈率 2", value: num(item.index_pe_2) }
      ]),
      compact("关联产品", [
        {
          label: "跟踪 ETF",
          value: item.link_count == null ? "—" : `${item.link_count} 只`,
          note: linkedNames(item)
        }
      ])
    );
  }

  if (type === "fund" || type === "money_fund") {
    result.push(
      compact("基金信息", [
        // 「类型」展示**基金小类**（混合型 / 指数型-股票…），不是资产大类「基金」——
        // type_label 是后者，拿它当类型读起来就是「类型：基金」零信息（用户 2026-12-21 反馈）。
        { label: "类型", value: fundTypeText(item) },
        {
          label: "最大回撤",
          value: pct(item.fund_max_drawdown),
          note:
            item.fund_max_drawdown == null
              ? undefined
              : [
                  item.fund_max_drawdown_window,
                  item.fund_max_drawdown_as_of
                    ? `截至 ${item.fund_max_drawdown_as_of}`
                    : null
                ]
                  .filter(Boolean)
                  .join(" · ")
        },
        {
          label: "关联产品",
          value: item.link_count == null ? "—" : `${item.link_count} 只`,
          note: linkedNames(item)
        }
      ])
    );
    result.push(todayFlowPartition(item, extras));
  }

  if (type === "stock" || type === "etf") {
    result.push(
      compact("关联产品", [
        {
          label: "关联标的",
          value: item.link_count == null ? "—" : `${item.link_count} 只`,
          note: linkedNames(item)
        }
      ])
    );
    result.push(todayFlowPartition(item, extras));
  }

  if (type === "manager") {
    result.push(
      compact("公司", [
        { label: "所属基金公司", value: text(item.manager_company) }
      ])
    );
  }

  return result.filter(
    (partition): partition is Partition => partition !== null
  );
}
