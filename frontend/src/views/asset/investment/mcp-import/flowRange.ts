// 默认拉取区间（#3328）。
//
// 为什么单独成函数：默认值直接决定「用户第一眼看到多少行」。给「今年 1 月 1 日
// 至今」是最常见的需求（今年到现在），而 `new Date()` 在测试里不可控 —— 传进
// 来才测得住边界（1 月 1 日当天、12 月 31 日）。

function pad(value: number): string {
  return String(value).padStart(2, "0");
}

/** `YYYY-MM-DD`（本地时区）：这是给用户看的日期，不是业务日，不必走上海时区换算 */
export function toDateText(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** 默认区间：今年 1 月 1 日 → 今天（含今天） */
export function defaultFlowRange(now: Date = new Date()): [string, string] {
  const start = new Date(now.getFullYear(), 0, 1);
  return [toDateText(start), toDateText(now)];
}
