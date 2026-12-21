import type { WatchlistItem } from "@/api/watchlist";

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
}

export interface Partition {
  title: string;
  facts: PartitionFact[];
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

function text(value: string | null | undefined): string {
  return value || "—";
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
export function partitionsOf(item: WatchlistItem | null): Partition[] {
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
        { label: "类型", value: text(item.type_label) },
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
