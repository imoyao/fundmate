/**
 * #3932：差异「忽略」的两种语义与文案（判据集中在这里，组件只负责呈现与二次确认）。
 *
 * - `temporary` 忽略本期：后端写 `is_permanent=false`，下期跑对账时 upsert 会把状态重置回
 *   `pending`，也就是「这条还会回来」——这是工作台一直以来的唯一档位；
 * - `permanent` 以后都不提醒：后端写 `is_permanent=true`，下期对账不再覆盖它（逃生舱）。
 *   撤销接口 `DELETE /discrepancies/<id>/ignore/`（#3872）能把永久忽略改回待办，
 *   所以「永久」仍可逆，但必须让用户在点下去的那一刻就知道自己在承诺什么。
 *
 * 为什么要区分：两种语义的后果差一个量级（一次重复劳动 vs 一条再也不出现的差异），
 * 界面上只写「忽略」而不给选择，等于替用户默认了较轻的那一种，同时也让较重的能力闲置。
 */

/** 下拉选择结果 */
export type IgnoreCommand = "temporary" | "permanent";

/** 永久忽略的二次确认标题 */
export const PERMANENT_IGNORE_TITLE = "以后都不提醒我";

/** 永久忽略的二次确认正文：说清后果 + 说清可逆（撤销入口在忽略后的提示里） */
export const PERMANENT_IGNORE_TEXT =
  "这条差异以后每期对账都不再列出，也不再计入待处理。误点了可以在忽略后的提示里撤销。";

/** 下拉项（顺序即呈现顺序）：短期与长期两种语义各占一行，不做折叠 */
export const IGNORE_OPTIONS: Array<{ command: IgnoreCommand; label: string }> =
  [
    { command: "temporary", label: "忽略本期（下期对账再看）" },
    { command: "permanent", label: "以后都不提醒我" }
  ];

/** 该选项是否要写 `is_permanent=true`（只有「以后都不提醒」是） */
export function isPermanentIgnore(command: IgnoreCommand): boolean {
  return command === "permanent";
}

/** 忽略成功后的提示文案：两种语义的后果不同，提示必须不一样 */
export function ignoredToastText(permanent: boolean): string {
  return permanent ? "以后不再提醒这条差异" : "已忽略该差异";
}
