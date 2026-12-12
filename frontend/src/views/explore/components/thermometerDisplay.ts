// frontend/src/views/explore/components/thermometerDisplay.ts
// 温度计卡片的纯展示派生：五档→色调、迷你走势点串、文案格式化。
// 抽成独立模块而不是写在 SFC 里：卡片刻度会被矩阵卡与详情面板共用，
// 且这些函数可直接单测（不依赖组件挂载）。
import type { ThermometerCard } from "@/api/thermometers";

/** 与 TemperatureLevelBadge 的 tone 契约一致：不新造色，只做五档→三色调映射。
 * `none` 表示「没有值」：无数据不该着温度色，否则「暂无数据」的卡反而比
 * 有数据的卡更抢眼（视觉权重与信息量成反比）。
 */
export type ThermometerTone = "low" | "mid" | "high" | "none";

export function toneOf(card: ThermometerCard): ThermometerTone {
  if (card.value === null) return "none";
  if (card.zone === "超低温" || card.zone === "低温") return "low";
  if (card.zone === "高温" || card.zone === "超高温") return "high";
  return "mid";
}

/** 数值格式化：null 显示「—」（0 是有效温度，不能被当成空值） */
export function valueText(card: ThermometerCard): string {
  return card.value === null ? "—" : String(Math.round(card.value));
}

export function deltaText(delta: number | null): string {
  if (delta === null) return "—";
  return `${delta > 0 ? "+" : ""}${delta.toFixed(1)}`;
}

export function percentileText(card: ThermometerCard): string {
  if (card.percentile !== null && card.percentile !== undefined) {
    return `${card.percentile}%`;
  }
  if (!card.has_history || card.extra.no_history) return "无历史";
  if (card.extra.partial_history) return "历史不足";
  return "—";
}

/**
 * 迷你走势区的降级文案（#3571）：返回 null 表示可画 spark。
 *
 * 能力声明优先于数据长度——`has_history=false` 的指标显示「无历史」而不是
 * 留一块空白让人以为图坏了；声明有历史但 trend 不足 2 点（首日 / 回算未就绪）
 * 显示「历史暂不可用」。旧口径靠 `trend.length` 猜能力，正是空图长期无人发现的根因。
 */
export function historyDisplayText(card: ThermometerCard): string | null {
  if (!card.has_history || card.extra.no_history) return "无历史";
  if (card.trend.length <= 1) return "历史暂不可用";
  return null;
}

/**
 * 迷你走势折线点串（viewBox 100×26）。
 * 值域按窗口内 min/max 拉伸（温度绝对值不重要，形状才重要）；全等时画中线，
 * 否则 max-min=0 会把所有点压到 y=0（顶边），看起来像「暴涨」。
 */
export function sparkPoints(trend: number[]): string {
  if (!trend.length) return "";
  const min = Math.min(...trend);
  const max = Math.max(...trend);
  const span = max - min || 1;
  return trend
    .map((value, index) => {
      const x = (index / Math.max(1, trend.length - 1)) * 100;
      const y = 24 - ((value - min) / span) * 22;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}
