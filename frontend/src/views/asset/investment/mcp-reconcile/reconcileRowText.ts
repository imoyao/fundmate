// 对账行的文案口径（#3328）：把「一边有、一边没有、差多少」翻成人话。
//
// 为什么单独成文件：同一句「差 +200 份」在五个分组里都要用，而这几个数的边界
// （null = 上游没给，不是 0）最容易写错 —— 写成 0 会让人以为「上游持仓是 0」。

import type { McpReconcileRow } from "@/api/mcp";

const QTY_FORMAT = { maximumFractionDigits: 2 } as const;
const PRICE_FORMAT = {
  minimumFractionDigits: 2,
  maximumFractionDigits: 4
} as const;

/** 一侧的持仓文案：数量 + 成本价；缺值一律「—」，不补 0 */
export function sideText(
  quantity: number | null | undefined,
  cost: number | null | undefined
): string {
  const qty =
    typeof quantity === "number"
      ? `${quantity.toLocaleString("zh-CN", QTY_FORMAT)} 份`
      : "—";
  const price =
    typeof cost === "number"
      ? `@ ¥${cost.toLocaleString("zh-CN", PRICE_FORMAT)}`
      : "";
  return price ? `${qty} ${price}` : qty;
}

/** 行右侧的差异短语（语气随状态变：成本差多为口径差，不用警告色） */
export function deltaText(row: McpReconcileRow): string {
  if (row.status === "only_upstream") return "上游有、本地没有";
  if (row.status === "only_local") return "本地有、上游没有";
  if (row.status === "match") return "一致";
  if (row.status === "quantity_diff") {
    const diff = row.diff.quantity;
    if (typeof diff !== "number") return "数量不一致";
    const sign = diff > 0 ? "+" : "";
    return `差 ${sign}${diff.toLocaleString("zh-CN", QTY_FORMAT)} 份`;
  }
  const pct = row.diff.costPct;
  if (typeof pct !== "number") return "成本不一致";
  return `成本差 ${(pct * 100).toFixed(1)}%`;
}

/** 差异语气：只有「一边有」和数量差用警告色 */
export function deltaTone(row: McpReconcileRow): "warn" | "muted" {
  return row.status === "cost_diff" || row.status === "match"
    ? "muted"
    : "warn";
}
