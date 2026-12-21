/**
 * 基金抽屉「当前净值 / 当日涨跌幅」锚点口径（#1864）。
 *
 * 用户反馈：场外基金抽屉进来只有两个裸数字，没有文字说明，认不出哪个是净值、哪个是涨跌。
 * 原锚点分支（nav）把净值放主位、副行只写「组合净值 / 截至」，与场内（价格 + 涨跌副行）
 * 的语言不一致。这里给基金单独一组带标签的锚点数据，纯函数以便单测。
 *
 * 口径约束：
 * - 净值 = `current_price`（后端 compute_latest_quote 下发的确认单位净值），4 位小数、不带货币符号；
 * - 涨跌幅 = `change_pct`；缺失返回 null，由视图降级为「暂无涨跌数据」，**不填 0**；
 * - 只有场外基金（asset_type=fund / money_fund，venue=OTC）走这条口径；
 *   场内基金、ETF 仍走「最新价 + 涨跌幅」的价格锚点。
 */
import type { WatchlistItem } from "@/api/watchlist";

export interface NavAnchor {
  navLabel: string;
  nav: number;
  navDate?: string | null;
  changePct: number | null;
}

/** 是否场外基金：只有这一类用「当前净值」锚点（场内基金看最新价） */
export function isOffExchangeFund(item: WatchlistItem | null): boolean {
  if (!item) return false;
  const type = (item.asset_type ?? "").toLowerCase();
  return (type === "fund" || type === "money_fund") && item.venue === "OTC";
}

/** 场外基金锚点：净值缺失整块不渲染（返回 null）；涨跌幅缺失返回 null 由视图降级 */
export function navAnchorOf(item: WatchlistItem | null): NavAnchor | null {
  if (!isOffExchangeFund(item)) return null;
  const nav = item?.current_price;
  if (nav == null || nav === 0) return null;
  const change = item?.change_pct;
  return {
    navLabel: "当前净值",
    nav,
    navDate: item?.price_as_of ?? null,
    changePct: typeof change === "number" && isFinite(change) ? change : null
  };
}
