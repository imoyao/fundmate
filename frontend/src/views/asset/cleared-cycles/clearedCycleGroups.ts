// src/views/asset/cleared-cycles/clearedCycleGroups.ts
/**
 * 清仓轮次「按月分组」的纯函数。
 *
 * 为什么要按月的卡片而不是表格：这一块挂在**账户详情页页尾**，语境是「这个账户的
 * 复盘」，纵向时间流比表格好读；表格那份在复盘页（`ClearedCyclesTable`）已经有，
 * 再放一份只是重复。App 端「已清仓」页也是同一个形态（按月折叠 + 当月合计）。
 *
 * 纪律：
 * - **不重算盈亏**，只做求和与分组；单个周期的数字一律来自后端；
 * - 合计为 `null` 与 `0` 必须区分：全部周期都不可算时给 `null`（显示 `--`），
 *   不能把「算不出」渲染成「不赚不亏」；
 * - 未知月份（`last_sell_date` 缺失）单独成组排在最后，不塞进任何一个月——
 *   归错月比不归月更糟，用户会按月对账。
 */
import type { ClearedCycle } from "@/api/summary";

/** 无法归月时的组键（`last_sell_date` 为 null） */
export const UNKNOWN_MONTH_KEY = "unknown";

export interface CycleMonthGroup {
  /** `YYYY-MM`，或 `UNKNOWN_MONTH_KEY` */
  key: string;
  /** 组头文案：「2026 年 11 月」/「日期缺失」 */
  label: string;
  /** 当月已实现盈亏合计；null = 当月一个都算不出（不是 0） */
  totalPnl: number | null;
  /** 当月不可算的周期数（合计里没含它们，需在组头提示） */
  unknownCount: number;
  cycles: ClearedCycle[];
}

/** `2026-11` → `2026 年 11 月`；非法输入原样返回，不抛 */
export function monthLabel(key: string): string {
  if (key === UNKNOWN_MONTH_KEY) return "日期缺失";
  const [year, month] = key.split("-");
  if (!year || !month) return key;
  return `${year} 年 ${Number(month)} 月`;
}

/** 取周期所属月份；`last_sell_date` 形如 `2026-11-09`，缺日也能取到月 */
function monthOf(cycle: ClearedCycle): string {
  const iso = cycle.last_sell_date;
  if (!iso || iso.length < 7) return UNKNOWN_MONTH_KEY;
  return iso.slice(0, 7);
}

/**
 * 按月分组，组内按末卖日降序、组间按月份降序，未知月份固定排最后。
 *
 * 组内排序用**字符串**比较 ISO 日期：定长零填充，字典序即时间序，不必转 Date
 * （转 Date 会引入时区问题——`new Date('2026-11-09')` 按 UTC 解析，东八区可能落到前一天）。
 */
export function groupCyclesByMonth(cycles: ClearedCycle[]): CycleMonthGroup[] {
  const buckets = new Map<string, ClearedCycle[]>();
  for (const cycle of cycles ?? []) {
    const key = monthOf(cycle);
    const list = buckets.get(key);
    if (list) list.push(cycle);
    else buckets.set(key, [cycle]);
  }

  const groups: CycleMonthGroup[] = [];
  for (const [key, list] of buckets) {
    list.sort((a, b) =>
      (b.last_sell_date ?? "").localeCompare(a.last_sell_date ?? "")
    );
    const known = list.filter(
      c => c.realized_pnl !== null && c.realized_pnl !== undefined
    );
    groups.push({
      key,
      label: monthLabel(key),
      totalPnl: known.length
        ? round2(known.reduce((sum, c) => sum + (c.realized_pnl as number), 0))
        : null,
      unknownCount: list.length - known.length,
      cycles: list
    });
  }

  groups.sort((a, b) => {
    if (a.key === UNKNOWN_MONTH_KEY) return 1;
    if (b.key === UNKNOWN_MONTH_KEY) return -1;
    return b.key.localeCompare(a.key);
  });
  return groups;
}

/**
 * 求和后保留两位。
 *
 * 浮点累加会出现 `594.6999999999999`；`toFixed` 转回数字是**展示层舍入**，不改口径
 * （单个周期的值仍是后端原值，这里只处理"很多个两位小数相加"的固有误差）。
 */
function round2(value: number): number {
  return Math.round(value * 100) / 100;
}
