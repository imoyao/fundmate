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

/**
 * 一侧的持仓文案：数量 + 明确标注的成本价。
 * 不写 `@`（券商账单简写，用户看不懂它指成本/均价/现价），等号关系用「· 成本 ¥」直述。
 * 缺值一律「—」，不补 0。
 */
export function sideText(
  quantity: number | null | undefined,
  cost: number | null | undefined
): string {
  const qty =
    typeof quantity === "number"
      ? `${quantity.toLocaleString("zh-CN", QTY_FORMAT)} 份`
      : "—";
  const costText =
    typeof cost === "number"
      ? `成本 ¥${cost.toLocaleString("zh-CN", PRICE_FORMAT)}`
      : "";
  return costText ? `${qty} · ${costText}` : qty;
}

function money(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `¥${value.toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  })}`;
}

/** 上游一侧：有数量/成本按原口径；只有市值（连接器）时展示市值，不伪造份数 */
export function upstreamSideText(row: McpReconcileRow): string {
  const up = row.upstream;
  if (!up) return "—";
  if (
    typeof up.quantity !== "number" &&
    typeof up.costPrice !== "number" &&
    typeof up.marketValue === "number"
  ) {
    return `市值 ${money(up.marketValue)}`;
  }
  return sideText(up.quantity, up.costPrice);
}

/** 本地一侧：只有市值口径时追加市值，方便与上游直接对照 */
export function localSideText(row: McpReconcileRow): string {
  const local = row.local;
  if (!local) return "—";
  const base = sideText(local.quantity, local.avgPrice);
  const marketOnly = row.upstream
    ? typeof row.upstream.quantity !== "number" &&
      typeof row.upstream.costPrice !== "number"
    : false;
  if (marketOnly && typeof local.marketValue === "number") {
    return `${base} · 市值 ${money(local.marketValue)}`;
  }
  return base;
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
  if (row.status === "market_value_diff") {
    const diff = row.diff.marketValue;
    if (typeof diff !== "number") return "市值不一致";
    const sign = diff > 0 ? "+" : "";
    return `差 ${sign}${money(diff)}`;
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
