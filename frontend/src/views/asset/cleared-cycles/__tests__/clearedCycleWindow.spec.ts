// src/views/asset/cleared-cycles/__tests__/clearedCycleWindow.spec.ts
/**
 * 清仓轮次「按月分批 + 按月折叠」的判据。
 *
 * 分两层：
 * 1. 纯函数（分批数量、剩余量、默认展开、切换语义）—— 这是真正的行为断言；
 * 2. 源码级守卫 —— 组件必须**消费**这些函数。只测纯函数不测消费，等于允许有人
 *    把 `v-for="group in visibleGroups"` 改回 `v-for="group in groups"`：函数全绿，
 *    页面照样一次铺开 193 轮（账户 12 的真实规模）。
 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import type { CycleMonthGroup } from "../clearedCycleGroups";
import {
  MONTH_BATCH_SIZE,
  defaultExpandedKeys,
  remainingCycleCount,
  remainingMonthCount,
  takeMonths,
  toggleExpanded
} from "../clearedCycleWindow";

const readSource = (rel: string): string =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

/** 造一个组：只需 key 与轮数，分批逻辑不看盈亏 */
const mkGroup = (key: string, cycleCount: number): CycleMonthGroup => ({
  key,
  label: key,
  totalPnl: null,
  unknownCount: 0,
  cycles: Array.from({ length: cycleCount }, (_, i) => ({
    identity: `${key}#${i}`,
    cycle_number: 1
  })) as CycleMonthGroup["cycles"]
});

/** 逼近真实规模：账户 12 = 43 个月 / 193 轮（最密一个月 14 轮） */
const REAL_SCALE = (() => {
  const counts = [
    14, 13, 10, 10, 9, 8, 8, 7, 7, 7, 6, 6, 6, 5, 5, 5, 5, 4, 4, 4, 4, 3, 3, 3,
    3, 3, 3, 2, 2, 2, 2, 2, 2, 2, 2, 1, 1, 1, 1, 1, 1, 1, 1
  ];
  return counts.map((n, i) =>
    mkGroup(`2026-${String(43 - i).padStart(2, "0")}`, n)
  );
})();

describe("清仓轮次分批：单位是月，不是行", () => {
  it("默认只取前 6 个月，不会把 43 个月一次铺开", () => {
    expect(MONTH_BATCH_SIZE).toBe(6);
    const visible = takeMonths(REAL_SCALE, MONTH_BATCH_SIZE);
    expect(visible).toHaveLength(6);
    expect(visible.map(g => g.key)).toEqual(
      REAL_SCALE.slice(0, 6).map(g => g.key)
    );
  });

  it("剩余月数与剩余轮数都按「未显示的那部分」算", () => {
    expect(remainingMonthCount(REAL_SCALE, MONTH_BATCH_SIZE)).toBe(37);
    const tail = REAL_SCALE.slice(6).reduce((n, g) => n + g.cycles.length, 0);
    expect(remainingCycleCount(REAL_SCALE, MONTH_BATCH_SIZE)).toBe(tail);
  });

  it("剩余量随按钮点击递减，最后一屏两种计数都归零", () => {
    let shown = MONTH_BATCH_SIZE;
    const steps: number[] = [];
    while (remainingMonthCount(REAL_SCALE, shown) > 0) {
      shown += MONTH_BATCH_SIZE;
      steps.push(remainingMonthCount(REAL_SCALE, shown));
    }
    // 43 个月 / 每批 6 ⇒ 6,0 步后到底；步数必须是单调递减
    expect(steps).toEqual([...steps].sort((a, b) => b - a));
    expect(steps[steps.length - 1]).toBe(0);
    expect(takeMonths(REAL_SCALE, shown)).toHaveLength(REAL_SCALE.length);
    expect(remainingCycleCount(REAL_SCALE, shown)).toBe(0);
  });

  it("边界：空数据 / 负数或 0 显示量不炸、不多给", () => {
    expect(takeMonths(undefined, MONTH_BATCH_SIZE)).toEqual([]);
    expect(takeMonths([], MONTH_BATCH_SIZE)).toEqual([]);
    expect(takeMonths(REAL_SCALE, 0)).toEqual([]);
    expect(takeMonths(REAL_SCALE, -3)).toEqual([]);
    expect(remainingMonthCount(undefined, 6)).toBe(0);
    expect(remainingCycleCount(undefined, 6)).toBe(0);
    // 显示量超过总数：不重复、不越界
    expect(takeMonths(REAL_SCALE, 999)).toHaveLength(REAL_SCALE.length);
    expect(remainingMonthCount(REAL_SCALE, 999)).toBe(0);
  });
});

describe("清仓轮次折叠：默认只展开最近一个月", () => {
  it("默认展开集合只有第一个月（不是全部，也不是全折叠）", () => {
    const keys = defaultExpandedKeys(REAL_SCALE);
    expect([...keys]).toEqual([REAL_SCALE[0].key]);
    expect(keys.size).toBe(1);
  });

  it("空数据时没有展开项", () => {
    expect(defaultExpandedKeys(undefined).size).toBe(0);
    expect(defaultExpandedKeys([]).size).toBe(0);
  });

  it("切换是「换一份 Set」，不是原地改（原地改不触发 Vue 更新）", () => {
    const before = new Set<string>(["a"]);
    const after = toggleExpanded(before, "b");
    expect([...after].sort()).toEqual(["a", "b"]);
    expect(before.size).toBe(1); // 入参没被污染
    const collapsed = toggleExpanded(after, "a");
    expect([...collapsed]).toEqual(["b"]);
  });
});

describe("消费侧守卫：组件真的用了分批与折叠", () => {
  const cards = readSource("../ClearedCycleCards.vue");
  const month = readSource("../ClearedCycleMonth.vue");

  it("月度分组只渲染 visibleGroups（回退成 groups 会一次铺开全部历史）", () => {
    expect(cards).toMatch(/v-for="group in visibleGroups"/);
    expect(cards).not.toMatch(/v-for="group in groups"/);
  });

  it("底部「显示更早」按钮绑定 showNextBatch，且文案按实际剩余月数说", () => {
    expect(cards).toMatch(/@click="showNextBatch"/);
    expect(cards).toMatch(/nextBatchMonths/);
    expect(cards).toMatch(/remainingMonths/);
  });

  it("换数据时必须重置分批与展开（否则新范围沿用旧计数）", () => {
    expect(cards).toMatch(/watch\(\s*allGroups/);
    expect(cards).toMatch(/visibleCount\.value = MONTH_BATCH_SIZE/);
    expect(cards).toMatch(/expandedKeys\.value = defaultExpandedKeys/);
  });

  it("月头是可点击按钮且带 aria-expanded，行只在展开时渲染", () => {
    expect(month).toMatch(/:aria-expanded="expanded"/);
    expect(month).toMatch(/@click="emit\('toggle', group\.key\)"/);
    // v-if 而不是 v-show：折叠的月不该把行留在 DOM 里（193 行照样进文档）
    expect(month).toMatch(/<ul v-if="expanded"/);
  });
});
