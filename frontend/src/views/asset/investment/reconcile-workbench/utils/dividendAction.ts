/**
 * 「分红证据缺口这条待办该给哪几个按钮」的判据（纯函数，无 Vue 依赖，可单测）。
 *
 * ## 为什么要有这个函数
 *
 * 三个按钮的显示条件分散在组件里容易分叉：给「缺买入流水」的项显示「重算」会被
 * 后端闸门拒（没买入证据），给没重算过的项显示「撤销」点了没反应。判据收口在这里，
 * 构建队列时标一次 `undoable`，组件只读结果。
 */
import type { DividendEvidenceItem } from "@/api/reconciliation";

export type DividendActionKey = "goTrail" | "recompute" | "undo";

/** 抽屉上抛的分红动作载荷（供 ReconQueueDetail 的 emit 声明复用，省去两处 import） */
export type DividendActionEmit = [
  key: DividendActionKey,
  row: DividendEvidenceItem
];

/** 动作 → 文案（判据与文案同源，避免按钮说重算、实际开补流水） */
export const DIVIDEND_ACTION_LABELS: Record<DividendActionKey, string> = {
  goTrail: "去补买入流水",
  recompute: "重算分红",
  undo: "撤销上次重算"
};

/**
 * 分红证据项的动作列表（顺序即按钮顺序，首项为主按钮）。
 *
 * - 「去补买入流水」恒在：这是根因解法，缺买入流水的必须先补；
 * - 「重算」只在 `recomputable`（已有买入证据、分红早于买入）——缺买入流水的重算
 *   会被后端闸门拒；
 * - 「撤销」只在本次会话重算过（有 log id，由队列项 `undoable` 带入）。
 */
export function dividendActionsOf(
  row: DividendEvidenceItem,
  undoable: boolean
): DividendActionKey[] {
  const keys: DividendActionKey[] = ["goTrail"];
  if (row.recomputable) keys.push("recompute");
  if (undoable) keys.push("undo");
  return keys;
}
