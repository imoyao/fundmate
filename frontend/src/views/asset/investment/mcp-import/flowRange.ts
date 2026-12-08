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

/** 往前 N 个月（日期超过目标月天数时收到月末，避免 5-31 减 3 月变成 3-3） */
function monthsBefore(now: Date, months: number): Date {
  const year = now.getFullYear();
  const month = now.getMonth() - months;
  const lastDay = new Date(year, month + 1, 0).getDate();
  return new Date(year, month, Math.min(now.getDate(), lastDay));
}

export interface RangePreset {
  key: string;
  label: string;
  range: [string, string];
}

/**
 * 常用区间快捷项：多数人要么补全年、要么只看最近一两个月。
 * 只做「填值」，不替用户提交 —— 点一下仍要再点主按钮才拉取，避免误触即请求上游。
 */
export function rangePresets(now: Date = new Date()): RangePreset[] {
  const end = toDateText(now);
  return [
    { key: "year", label: "今年", range: defaultFlowRange(now) },
    {
      key: "q3",
      label: "近 3 个月",
      range: [toDateText(monthsBefore(now, 3)), end]
    },
    {
      key: "m1",
      label: "近 1 个月",
      range: [toDateText(monthsBefore(now, 1)), end]
    }
  ];
}
