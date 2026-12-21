/**
 * 盘后「收盘快照」是否该取数的**唯一判据**（#1864）。
 *
 * ## 为什么需要它
 *
 * 收盘快照是「当日盈亏」真实值的唯一来源（股票收盘价 / 基金官方净值）。它的
 * 触发点是 `useRealtimeQuotes.start()`，而 `start()` 在页面 setup 时就跑——
 * **那一刻消费方的 holdings 依赖首个接口，还是空集合**。
 *
 * 旧实现把「当天已取过」的标记写在判空**之前**：
 *
 *     closingSnapshotFetchedFor = today;
 *     const holdings = getHoldings();
 *     if (holdings.length === 0) return;   // ← 名额已被吃掉
 *
 * ⇒ 首轮空集合把当天的名额吃干，之后 holdings 就绪也没有第二次机会
 * （`manualRefresh` 在盘后 `canFetch()===false` 直接 return）⇒
 * **这一整天都不会取收盘快照**，收盘后「当日盈亏」整列空白（股票和基金都没有）。
 *
 * 抽成纯函数的三条理由：可单测（composable 依赖 localStorage/JSONP，vitest node
 * 环境跑不了）、判据只有一处（与 `marketHours.ts` 同手法）、
 * **「什么时候消耗名额」这件事本身就该被断言**。
 */

/** 判据入参：时钟 / 日历 / 名额 / 数据就绪度 全部由调用方注入 */
export interface ClosingSnapshotGateInput {
  /** 当前时刻 */
  now: Date;
  /** 今天是否交易日（后端交易日历；失败时调用方传 false = 保守停抓） */
  isTradingDay: boolean;
  /** 已取快照的日期（`YYYY-MM-DD`）；null = 还没取过 */
  fetchedFor: string | null;
  /** 今天的本地日期（`YYYY-MM-DD`） */
  today: string;
  /** 消费方 holdings 条数（0 = 数据还没到，**不能**消耗名额） */
  holdingsCount: number;
  /** 是否已收盘（注入 `isAfterTradingClose(now)` 的结果，便于单测） */
  afterClose: boolean;
}

/** 判据结果：`proceed` 为 true 时才发请求、才消耗当天名额 */
export interface ClosingSnapshotGateResult {
  proceed: boolean;
  /** 不取的原因（`proceed=false` 时给出，便于日志与单测断言） */
  reason:
    | "ok"
    | "already-fetched-today"
    | "not-trading-day"
    | "not-after-close"
    | "holdings-empty";
}

/**
 * 盘后收盘快照取数闸门。
 *
 * 顺序有意义：**「能不能发请求」四问全部通过之后，调用方才能置 `fetchedFor`**。
 * 特别地 `holdings-empty` 必须早于「消耗名额」——这正是 #1864 的根因。
 */
export function closingSnapshotGate(
  input: ClosingSnapshotGateInput
): ClosingSnapshotGateResult {
  if (input.fetchedFor === input.today) {
    return { proceed: false, reason: "already-fetched-today" };
  }
  if (!input.isTradingDay) return { proceed: false, reason: "not-trading-day" };
  if (!input.afterClose) return { proceed: false, reason: "not-after-close" };
  if (input.holdingsCount <= 0) {
    return { proceed: false, reason: "holdings-empty" };
  }
  return { proceed: true, reason: "ok" };
}
