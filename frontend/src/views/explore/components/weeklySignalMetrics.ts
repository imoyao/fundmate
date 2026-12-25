// 中欧财富/qiangungun「本周信号」周度市场观点的展示纯函数。
// 口径：市场级周度观点文本（非组合专属、非数值指标）——
// 只做「有值才渲染」的收敛，不编造缺失项。

import type { QiangungunSignalData } from "@/api/market";

/** 正文取「综述」优先、回退「摘要」；都空返回空串（调用方据此不渲染正文）。 */
export function weeklySignalView(data: QiangungunSignalData | null): string {
  return data?.synthesize_view || data?.abstract || "";
}

/** 周期文案：起止日期都齐才拼「起 — 止」，否则空串（不拿半截日期编区间）。 */
export function weeklySignalPeriod(data: QiangungunSignalData | null): string {
  if (!data) return "";
  return data.departure_date && data.end_date
    ? `${data.departure_date} — ${data.end_date}`
    : "";
}

/** 标题或正文至少一项有值，才渲染数据卡。 */
export function hasWeeklySignal(data: QiangungunSignalData | null): boolean {
  return !!(data && (data.title || weeklySignalView(data)));
}
