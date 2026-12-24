/**
 * 组合结构清单的前端纯逻辑（#1943 P1）。
 *
 * 后端把四块事实汇总成一张阈值诊断表（`structure_checklist`），本模块只做三件事：
 * 1. **摘要行文案**：需核查 / 留意 / 未超阈值 / 数据不足 四个计数；
 * 2. **档位 → CSS 修饰类**（配色由前端令牌决定，后端只给稳定枚举）；
 * 3. **值文案**：缺数一律「—」，**绝不写 0** —— 「没算出来」与「算出来是 0%」是两件事。
 *
 * 不做的事：不重算阈值、不把四项加总成一个分数（后端刻意不给总分，
 * 前端也不该自己造一个 —— 总分会被读成评级，而阈值诊断不是评级）。
 */
import type {
  PortfolioStructureChecklist,
  PortfolioStructureChecklistItem
} from "@/api/holdingOverlap";

export const CHECKLIST_LEVELS = ["alert", "watch", "ok", "unknown"] as const;

export type ChecklistLevel = (typeof CHECKLIST_LEVELS)[number];

/** 档位 → CSS 修饰类（`is-alert` / `is-watch` / `is-ok` / `is-unknown`） */
export function levelClass(level: string): string {
  return `is-${CHECKLIST_LEVELS.includes(level as ChecklistLevel) ? level : "unknown"}`;
}

/** 值文案：缺数「—」不补 0；百分数保留 2 位（后端已是百分数口径） */
export function formatValuePct(value: number | null | undefined): string {
  return value == null ? "—" : `${value.toFixed(2)}%`;
}

/** 摘要计数行：四档全列出（0 也显示，避免「缺一条」被读成「没查」） */
export function summarySegments(
  checklist: PortfolioStructureChecklist | null | undefined
): Array<{ level: ChecklistLevel; label: string; count: number }> {
  const counts = checklist?.counts;
  if (!counts) return [];
  return [
    { level: "alert", label: "需核查", count: counts.alert ?? 0 },
    { level: "watch", label: "留意", count: counts.watch ?? 0 },
    { level: "ok", label: "未超阈值", count: counts.ok ?? 0 },
    { level: "unknown", label: "数据不足", count: counts.unknown ?? 0 }
  ];
}

/** 清单整体是否「真的算出来了」：不可用时上层显示 reason，而不是摆一排「—」 */
export function checklistUsable(
  checklist: PortfolioStructureChecklist | null | undefined
): boolean {
  return checklist?.available === true && (checklist.items?.length ?? 0) > 0;
}

/** 是否有需要用户注意的项（需核查 / 留意）—— 摘要条据此选语气，不改文案 */
export function needsAttention(
  checklist: PortfolioStructureChecklist | null | undefined
): boolean {
  const counts = checklist?.counts;
  if (!counts) return false;
  return (counts.alert ?? 0) + (counts.watch ?? 0) > 0;
}

/** 单行的值前缀（「经理甲」这类主体名）；无主体返回空串 */
export function subjectOf(item: PortfolioStructureChecklistItem): string {
  return item.subject ? `${item.subject} ` : "";
}
