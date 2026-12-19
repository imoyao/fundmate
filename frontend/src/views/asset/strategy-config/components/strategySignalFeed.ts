import type {
  DiagnosisItem,
  EngineStrategyMeta,
  SignalAction
} from "@/api/strategyEngine";
import { productRoute } from "@/utils/productIdentity";
import {
  actionDisplay,
  actionExplain,
  actionLabel,
  humanizeReason,
  stateSinceText,
  strategyName
} from "./diagnosisModel";

/**
 * 策略信号 → 可渲染条目（设计：`docs/design/strategy-diagnosis-in-notifications.md` §3）。
 *
 * 三处共用（消息中心顶部 / 首页近期动态 / 产品详情策略信号），所以是纯函数：
 * 排序、去重、截断、跳转路径全部可单测，组件只负责画。
 *
 * 合规：`actionLabel` 是后端契约词（只用于 `title` / 读屏），页面显示一律用
 * `actionDisplay`；本模块不产生任何「建议买入 / 建议卖出」措辞。
 */

export interface SignalFeedItem {
  /** `${symbol}:${strategy_code}`，列表 key 与去重键共用 */
  key: string;
  symbol: string;
  name: string;
  assetType: string;
  strategyCode: string;
  strategyName: string;
  action: SignalAction;
  /** 契约词（「离场区间」），只作 title / aria */
  actionLabel: string;
  /** 页面显示词（「跌破长期线」） */
  actionDisplay: string;
  /** 可复算的区间解释，详情页展开用 */
  actionExplain: string;
  reason: string;
  /** `MM-DD`；日期不可解析时为空串（不猜、不编） */
  timeText: string;
  /** 「该状态自 X 日起」；不满足条件时为空串 */
  sinceText: string;
  path: string;
}

/** 关注度排序：离场 > 减仓 > 持有 > 买入；`watch` 不收录（暂不判定，进列表只会稀释注意力） */
const SIGNAL_ORDER: Record<SignalAction, number> = {
  sell: 0,
  reduce: 1,
  hold: 2,
  buy: 3,
  watch: 4
};

/** `YYYY-MM-DD` → `MM-DD`；其它形态一律空串（后端 `as_of` 可能为 null） */
function shortDate(value: string | null | undefined): string {
  if (!value) return "";
  const matched = /^\d{4}-(\d{2})-(\d{2})$/.exec(value);
  return matched ? `${matched[1]}-${matched[2]}` : "";
}

/**
 * 详情页路径；品类不在 `DETAIL_ASSET_TYPES`（如 `bond`）时回退策略配置页。
 *
 * 回退是**预期降级**，不是缺陷：可转债详情一期只做外链，没有策略区块可落。
 */
function feedPath(
  assetType: string,
  symbol: string,
  strategyCode: string
): string {
  const query = `section=signal&strategy=${encodeURIComponent(strategyCode)}`;
  const base = productRoute({ assetType, symbol });
  if (base) return `${base}?${query}`;
  return `/asset/strategies?symbol=${encodeURIComponent(symbol)}&strategy=${encodeURIComponent(strategyCode)}`;
}

/**
 * 把诊断结果摊平成条目。
 *
 * @param limit 截断条数；`total` 始终是截断前的条数，供「另有 n 条」使用。
 */
export function toSignalFeedItems(
  items: DiagnosisItem[],
  strategies: EngineStrategyMeta[] | undefined,
  limit: number
): { items: SignalFeedItem[]; total: number } {
  const rows: SignalFeedItem[] = [];

  for (const item of items) {
    // 样本不足时 signals 里的结论不可信（`data_sufficient=false`），不得进「当前信号」
    if (!item.data_sufficient) continue;
    for (const signal of item.signals ?? []) {
      if (signal.action === "watch") continue;
      const asOf = signal.as_of ?? item.as_of ?? "";
      rows.push({
        key: `${item.symbol}:${signal.strategy_code}`,
        symbol: item.symbol,
        name: item.name || item.symbol,
        assetType: item.asset_type,
        strategyCode: signal.strategy_code,
        strategyName: strategyName(strategies, signal.strategy_code),
        action: signal.action,
        actionLabel: actionLabel(signal.action),
        actionDisplay: actionDisplay(signal.action, signal.strategy_code),
        actionExplain: actionExplain(signal.action, signal.strategy_code),
        reason: humanizeReason(signal.reason || ""),
        timeText: shortDate(asOf),
        sinceText: stateSinceText(signal.state_since, signal.action),
        path: feedPath(item.asset_type, item.symbol, signal.strategy_code)
      });
    }
  }

  rows.sort((a, b) => {
    const byAction = SIGNAL_ORDER[a.action] - SIGNAL_ORDER[b.action];
    if (byAction !== 0) return byAction;
    if (a.timeText !== b.timeText) return a.timeText < b.timeText ? 1 : -1;
    return a.name.localeCompare(b.name, "zh-CN");
  });

  // 同标的同策略只留一条：排序后第一条即优先级最高的那条
  const seen = new Set<string>();
  const unique = rows.filter(row => {
    if (seen.has(row.key)) return false;
    seen.add(row.key);
    return true;
  });

  return {
    items: unique.slice(0, Math.max(0, limit)),
    total: unique.length
  };
}
