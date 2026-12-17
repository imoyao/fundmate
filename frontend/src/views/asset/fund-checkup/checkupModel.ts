// 自选体检纯函数：数值格式、数据分组、筛选（2026-12-17 重构）。
// 全是纯函数，入参是行/数据，不读组件状态，便于单测锁死口径。
import type {
  FundCheckupData,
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

/** 数据分组：异常组（默认展开） + 其余组（折叠，含正常与数据不足）。 */
export interface CheckupGroups {
  abnormal: FundCheckupItem[];
  normal: FundCheckupItem[];
  missing: FundCheckupItem[];
}

export function groupItems(data: FundCheckupData | null): CheckupGroups {
  const items = data?.items ?? [];
  return {
    abnormal: items.filter(i => i.is_abnormal),
    normal: items.filter(i => !i.is_abnormal && i.data_status === "ok"),
    missing: items.filter(i => !i.is_abnormal && i.data_status === "missing")
  };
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
