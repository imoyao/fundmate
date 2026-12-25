import type { WatchlistAlertType } from "@/api/watchlistAlerts";

/**
 * 详情页提醒的常用阈值快捷标签（#1968）。
 *
 * 仅映射到后端已有的幅度类规则：单日涨幅 / 单日跌幅 / 回撤。标签显示用户语言
 * （+5% / -5% / 回撤 10%），实际落库的类型与阈值由 `alertType` / `threshold` 决定。
 */
export interface AlertQuickPreset {
  key: string;
  label: string;
  hint: string;
  alertType: WatchlistAlertType;
  threshold: number;
}

export const ALERT_QUICK_PRESETS: readonly AlertQuickPreset[] = [
  {
    key: "up-3",
    label: "+3%",
    hint: "单日涨幅达到 3% 时提醒",
    alertType: "CHANGE_UP",
    threshold: 3
  },
  {
    key: "up-5",
    label: "+5%",
    hint: "单日涨幅达到 5% 时提醒",
    alertType: "CHANGE_UP",
    threshold: 5
  },
  {
    key: "up-10",
    label: "+10%",
    hint: "单日涨幅达到 10% 时提醒",
    alertType: "CHANGE_UP",
    threshold: 10
  },
  {
    key: "down-5",
    label: "-5%",
    hint: "单日跌幅达到 5% 时提醒",
    alertType: "CHANGE_PCT",
    threshold: 5
  },
  {
    key: "drawdown-10",
    label: "回撤 10%",
    hint: "自高点回撤达到 10% 时提醒",
    alertType: "DRAWDOWN",
    threshold: 10
  }
];
