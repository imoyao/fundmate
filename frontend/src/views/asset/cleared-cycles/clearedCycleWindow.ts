// src/views/asset/cleared-cycles/clearedCycleWindow.ts
/**
 * 清仓轮次「按月分批 + 按月折叠」的纯函数。
 *
 * 为什么必须分批：账户详情页 / 产品详情页的卡片流一次铺开，长度等于这个账户
 * **全部历史**的清仓轮次。实测账户 12（同花顺·银河）有 193 轮、跨 43 个月，
 * 一屏约 6 行 ⇒ 光是这一块就是 30 多屏，页尾区块等于把页面撑成没有尽头。
 *
 * 为什么**按月分批**而不是按行分页：组头带「当月合计」，按行切会把同一个月劈到
 * 两页上，用户按月对账立刻错位（第一页底部 5 轮 2 月 + 第二页顶部 9 轮 2 月，
 * 两处合计都不等于月头那个数）。一个月是一整条记录，所以分批单位就是月。
 *
 * 纪律：
 * - 这里只算「显示多少 / 还剩多少 / 默认展开谁」，**不重算任何盈亏**；
 * - 折叠状态用 `Set<string>` 而不是每个组塞一个 `expanded` 字段——组的形状来自
 *   `groupCyclesByMonth`，是纯派生数据，往里塞 UI 状态会让同一份数据在不同
 *   调用点行为不一致。
 */
import type { CycleMonthGroup } from "./clearedCycleGroups";

/** 一批显示多少个月（不是多少行）。6 个月 ≈ 60~80 行封顶，约 1~2 屏 */
export const MONTH_BATCH_SIZE = 6;

/** 取前 `visibleCount` 个月 */
export function takeMonths(
  groups: CycleMonthGroup[] | undefined,
  visibleCount: number
): CycleMonthGroup[] {
  return (groups ?? []).slice(0, Math.max(0, visibleCount));
}

/** 还剩多少个月没显示（0 = 已到底） */
export function remainingMonthCount(
  groups: CycleMonthGroup[] | undefined,
  visibleCount: number
): number {
  return Math.max(0, (groups ?? []).length - Math.max(0, visibleCount));
}

/** 还没显示的月份里一共有多少轮（底部按钮的副标题用它，避免用户盲点） */
export function remainingCycleCount(
  groups: CycleMonthGroup[] | undefined,
  visibleCount: number
): number {
  return (groups ?? [])
    .slice(Math.max(0, visibleCount))
    .reduce((sum, group) => sum + group.cycles.length, 0);
}

/**
 * 默认展开哪些月：**只展开最近的这一个月**。
 *
 * 全展开 = 又把 193 轮铺回来了；全折叠 = 用户得先点一下才知道里面有东西。
 * 展开最近一个月让「最近清了几笔」直接可见，其余按月收着。
 */
export function defaultExpandedKeys(
  groups: CycleMonthGroup[] | undefined
): Set<string> {
  const first = (groups ?? [])[0];
  return new Set(first ? [first.key] : []);
}

/** 切换某个月的展开态，返回**新** Set（Vue 的 ref 靠引用变化触发更新） */
export function toggleExpanded(keys: Set<string>, key: string): Set<string> {
  const next = new Set(keys);
  if (next.has(key)) next.delete(key);
  else next.add(key);
  return next;
}
