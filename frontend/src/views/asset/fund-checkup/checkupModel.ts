// 自选体检纯函数：数值格式、持仓状态筛选、标签筛选、数据分组（2026-12-18 重构）。
// 全是纯函数，入参是行/数据，不读组件状态，便于单测锁死口径。
import type {
  FundCheckupData,
  FundCheckupHolding,
  FundCheckupItem
} from "@/api/products/fundCheckup";

export const DASH = "—";

/** 百分数格式化：后端 metrics 已是百分数（如 5.35 = 5.35%），不乘 100。
 *  收益类正数带 +；回撤以负数存储，不加 +（对齐 rankingCells.formatCell 口径）。 */
export function formatRate(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return DASH;
  return `${value > 0 ? "+" : ""}${value.toFixed(1)}%`;
}

/** 分位格式化：0~100 口径，直接显示整数百分比。 */
export function formatPercentile(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return DASH;
  return `${value.toFixed(0)}%`;
}

/** 规模格式化（亿元）。 */
export function formatScale(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return DASH;
  return `${value.toFixed(2)}亿`;
}

/** 经理在管天数 → 年（保留一位）；无数据降级「—」。 */
export function formatTenure(days: number | null | undefined): string {
  if (typeof days !== "number" || !Number.isFinite(days)) return DASH;
  return `${(days / 365).toFixed(1)}年`;
}

/** 持仓状态筛选：全部 / 持仓（当前有仓位）/ 仅自选（无当前仓位）。
 *  判据是后端 `holding` 摘要而非 `source`——source=both 也是持仓，仅自选才是无仓位。 */
export type CheckupSourceFilter = "all" | "holding" | "watch-only";

export function isHeld(item: FundCheckupItem): boolean {
  return item.holding !== null;
}

export function filterBySource(
  rows: FundCheckupItem[],
  filter: CheckupSourceFilter
): FundCheckupItem[] {
  if (filter === "all") return rows;
  if (filter === "holding") return rows.filter(isHeld);
  return rows.filter(row => !isHeld(row));
}

export interface CheckupSourceCounts {
  all: number;
  holding: number;
  watchOnly: number;
}

export function countBySource(rows: FundCheckupItem[]): CheckupSourceCounts {
  let holding = 0;
  for (const row of rows) {
    if (isHeld(row)) holding += 1;
  }
  return { all: rows.length, holding, watchOnly: rows.length - holding };
}

export interface CheckupLabelOption {
  label: string;
  count: number;
}

/** 关注标签选项：从异常行的 `abnormal_labels` 派生（按首次出现顺序稳定计数），
 *  不维护硬编码清单——后端新增标签类型时筛选栏自动跟上、旧标签清零即消失。 */
export function collectLabelOptions(
  rows: FundCheckupItem[]
): CheckupLabelOption[] {
  const counts = new Map<string, number>();
  for (const row of rows) {
    if (!row.is_abnormal) continue;
    for (const label of row.abnormal_labels) {
      counts.set(label, (counts.get(label) ?? 0) + 1);
    }
  }
  return [...counts.entries()].map(([label, count]) => ({ label, count }));
}

/** 持仓摘要的辅文案：持有天数 + 账户（单账户显示名称、多账户显示数量）。 */
export function holdingCaption(
  holding: FundCheckupHolding | null | undefined
): string {
  if (!holding) return "";
  const parts: string[] = [];
  if (typeof holding.holding_days === "number") {
    parts.push(`持有 ${holding.holding_days} 天`);
  }
  if (holding.accounts.length === 1) {
    parts.push(holding.accounts[0]);
  } else if (holding.accounts.length > 1) {
    parts.push(`${holding.accounts.length} 个账户`);
  }
  return parts.join(" · ");
}

/** 数据分组：异常组（默认展开） + 其余组（折叠，含正常与数据不足）。 */
export interface CheckupGroups {
  abnormal: FundCheckupItem[];
  normal: FundCheckupItem[];
  missing: FundCheckupItem[];
}

export function groupCheckupItems(items: FundCheckupItem[]): CheckupGroups {
  return {
    abnormal: items.filter(i => i.is_abnormal),
    normal: items.filter(i => !i.is_abnormal && i.data_status === "ok"),
    missing: items.filter(i => !i.is_abnormal && i.data_status === "missing")
  };
}

export function groupItems(data: FundCheckupData | null): CheckupGroups {
  return groupCheckupItems(data?.items ?? []);
}

/** 前端分页切片：纯函数，page 从 1 起。 */
export function paginate<T>(rows: T[], page: number, pageSize: number): T[] {
  const start = (page - 1) * pageSize;
  return rows.slice(start, start + pageSize);
}

/** 异常类型筛选：选中的标签集合为空 = 不过滤；否则任一命中即保留。 */
export function filterByLabels(
  rows: FundCheckupItem[],
  selected: string[]
): FundCheckupItem[] {
  if (!selected.length) return rows;
  return rows.filter(row =>
    selected.some(label => row.abnormal_labels.includes(label))
  );
}
