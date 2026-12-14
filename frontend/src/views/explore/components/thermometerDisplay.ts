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

/** 按 `group` 分段后的一组卡（组名来自后端，顺序取后端返回的首次出现顺序） */
export interface ThermometerCardGroup {
  key: string;
  name: string;
  cards: ThermometerCard[];
}

/**
 * 按组切分矩阵卡（#3585 矩阵改版后续）。
 *
 * 为什么不在前端写死 `broad/theme/emotion/bond` 的次序：指标清单与分组是后端
 * `registry` 的事（#3568 的立卡理由就是「新增指标不该改前端映射」）。这里只做
 * 「按出现顺序聚合」，后端插入新组或调整组内次序都能直接透出。
 *
 * 为什么必须分段而不是只删掉卡内的组名：同一屏里 3 张「大盘」重复标注，
 * 用户拿不到「这几张是一类」的信号；分段后组标题只说一次，卡内让位给温度本身。
 */
export function groupCards(cards: ThermometerCard[]): ThermometerCardGroup[] {
  const groups: ThermometerCardGroup[] = [];
  const index = new Map<string, ThermometerCardGroup>();
  for (const card of cards) {
    let group = index.get(card.group);
    if (!group) {
      group = { key: card.group, name: card.group_name, cards: [] };
      index.set(card.group, group);
      groups.push(group);
    }
    group.cards.push(card);
  }
  return groups;
}

/** 摊平后的一张卡：携带所属组名与「是否组首卡」，供单栅格渲染直接使用 */
export interface FlatGroupedCard {
  card: ThermometerCard;
  groupName: string;
  /** 组首卡：栅格连续排列后，组边界只能靠这一张的角标提示 */
  isGroupFirst: boolean;
}

/**
 * 摊平成单栅格序列（#3586）：卡片连续填满每一行，不按组切断。
 *
 * 取舍动机：分组栅格下每组末行必然留白（8 张=8 格空白、24 张仍是 8 格），
 * 而价债类组只有 1 张就吃掉一整行。实测 24 张时单栅格比分组栅格矮 511px。
 * 代价是组起点随流布局漂移，因此组信息只剩「组首卡角标」一个通道 +
 * 交互层的同组高亮（矩阵组件负责）。
 */
export function flatGrouped(cards: ThermometerCard[]): FlatGroupedCard[] {
  return groupCards(cards).flatMap(group =>
    group.cards.map((card, index) => ({
      card,
      groupName: group.name,
      isGroupFirst: index === 0
    }))
  );
}

/**
 * 相关产品名文案（#3585 矩阵改版后续）：`首只 等 N 只`，全文交给 `title`。
 *
 * 拼接基金全名实测能占 3 行（单只 26 字），把卡撑到不等高。总数用后端 `count`
 * 而不是 `names.length`——names 只保留前 3 只，用 names.length 会把「32 只」
 * 说成「3 只」。
 */
export function boundNamesText(count: number, names: string[]): string {
  if (!names.length) return "";
  if (count <= 1) return names[0];
  return `${names[0]} 等 ${count} 只`;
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
