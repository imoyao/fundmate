<!--
  ClearedCycleMonth · 清仓轮次卡片流里的**一个月**

  拆出来的理由：卡片流原来把「组头 + 行 + 折叠」全塞在 `ClearedCycleCards` 里，
  加上按月分批后必然破 400 行门槛（`scripts/check_vue_size.mjs`）。而「一个月」
  本来就是这组数据的自然单位（组头合计 + 组内行），独立成组件后父组件只负责
  「显示哪几个月 / 哪些月展开」。

  折叠态由父组件持有（`expanded` prop）：本组件不自己记状态，否则父组件切档位
  重新取数时，同一个 key 的展开记忆会串到新数据上（换了范围却还是「开着」，
  用户会以为筛选没生效）。
-->
<template>
  <section class="cc-month">
    <button
      type="button"
      class="cc-month__head"
      :aria-expanded="expanded"
      @click="emit('toggle', group.key)"
    >
      <span class="cc-month__label">{{ group.label }}</span>
      <span class="cc-month__count">{{ group.cycles.length }} 轮</span>
      <MoneyDisplay :value="group.totalPnl" show-sign auto-color size="sm" />
      <span v-if="group.unknownCount" class="cc-month__note">
        {{ group.unknownCount }} 轮不可算，未计入合计
      </span>
      <IconifyIconOffline
        :icon="expanded ? 'ep:arrow-up' : 'ep:arrow-down'"
        class="cc-month__chevron"
      />
    </button>

    <ul v-if="expanded" class="cc-month__list">
      <li v-for="cycle in group.cycles" :key="rowKey(cycle)">
        <button type="button" class="cc-row" @click="emit('select', cycle)">
          <span class="cc-row__name">
            <!-- 市场徽标（源 CNB #1684 四轮）：与明细表同源数据 ⇒ 判据成立 -->
            <ProductDisplay
              compact
              :name="cycle.name || ''"
              :symbol="cycle.symbol || ''"
              :badge="marketBadgeOf({ symbol: cycle.symbol })"
            />
          </span>
          <span class="cc-row__meta">
            {{ cycle.last_sell_date || "--" }} 清仓
            <template v-if="cycle.cycle_number > 1">
              · 第 {{ cycle.cycle_number }} 轮
            </template>
          </span>
          <span class="cc-row__nums">
            <span class="cc-row__pnl">
              <MoneyDisplay :value="cycle.realized_pnl" show-sign auto-color />
            </span>
            <RiseFallText
              v-if="cycle.pnl_pct !== null"
              :value="cycle.pnl_pct"
              size="sm"
            />
            <span v-else class="cc-row__na">--</span>
            <span class="cc-row__post" :title="postClearTitle(cycle)">
              {{ postClearLabel(cycle) }}
            </span>
          </span>
        </button>
      </li>
    </ul>
  </section>
</template>

<script setup lang="ts">
import { IconifyIconOffline } from "@/components/ReIcon";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import RiseFallText from "@/components/RiseFallText/index.vue";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import { marketBadgeOf } from "@/utils/marketBadge";
import type { ClearedCycle } from "@/api/summary";
import type { CycleMonthGroup } from "./clearedCycleGroups";

defineOptions({ name: "ClearedCycleMonth" });

defineProps<{
  group: CycleMonthGroup;
  expanded: boolean;
}>();

const emit = defineEmits<{
  toggle: [key: string];
  select: [cycle: ClearedCycle];
}>();

/** 同一标的可有多轮，键必须带 cycle_number，否则 v-for 会复用错行 */
const rowKey = (cycle: ClearedCycle): string =>
  `${cycle.identity || cycle.symbol}#${cycle.cycle_number}`;

/**
 * 清仓后涨跌幅：`null` 一律 `--`。
 *
 * 不在行内写四种「算不出」的原因——一列宽 88px 放不下，且四种原因的处置动作相同
 * （去看净值有没有更新）。原因放 `title`，需要的人悬浮能看到，不需要的人不被打断。
 */
const postClearLabel = (cycle: ClearedCycle): string => {
  if (cycle.post_clear_pct === null || cycle.post_clear_pct === undefined) {
    return "--";
  }
  const pct = `${cycle.post_clear_pct > 0 ? "+" : ""}${cycle.post_clear_pct.toFixed(2)}%`;
  return `清仓后 ${pct}`;
};

const postClearTitle = (cycle: ClearedCycle): string => {
  if (cycle.post_clear_pct !== null && cycle.post_clear_pct !== undefined) {
    const asOf = cycle.post_clear_as_of
      ? `（截至 ${cycle.post_clear_as_of}）`
      : "";
    const basis =
      cycle.post_clear_basis === "adj_close" ? "前复权收盘" : "净值";
    return `清仓后涨跌幅，按${basis}计算${asOf}`;
  }
  switch (cycle.post_clear_status) {
    case "no_nav_at_sell":
      return "算不出：清仓当日没有净值/收盘价";
    case "no_nav_after":
      return "算不出：清仓之后还没有更新的净值/收盘价";
    case "not_supported":
      return "算不出：该品类没有可信市价（经理/投顾组合/指数）";
    default:
      return "未计算清仓后涨跌幅";
  }
};
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

/* 断点走单一来源（#1571）：业务文件里不许写裸 `@media (width <= Npx)`，
   `scripts/guard_breakpoints.py` 会拦。 */

.cc-month__head {
  display: flex;
  gap: var(--space-2, 8px);
  align-items: baseline;
  width: 100%;
  padding: 0 0 var(--space-2, 8px);
  font: inherit;
  text-align: left;
  cursor: pointer;
  background: none;
  border: 0;
  border-bottom: 1px solid var(--divider-default);
}

.cc-month__label {
  font-size: var(--el-font-size-base, 14px);
  font-weight: 500;
  color: var(--text-primary);
}

.cc-month__count {
  font-size: var(--el-font-size-extra-small, 12px);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.cc-month__note {
  font-size: var(--el-font-size-extra-small, 12px);
  color: var(--text-tertiary-ink);
}

.cc-month__chevron {
  margin-left: auto;
  color: var(--text-tertiary-ink);
}

.cc-month__list {
  padding: 0;
  margin: 0;
  list-style: none;
}

.cc-row {
  display: grid;

  /* 三列：名称 / 日期 / 数字组。数字组要放「盈亏 + 涨跌幅 + 清仓后」三项，
     原 232px 装不下（实测「清仓后 -37.82%」被折成两行），加宽到 264px 并禁止折行。 */
  grid-template-columns: minmax(0, 1fr) 132px 264px;
  gap: var(--space-2, 8px) var(--space-3, 12px);
  align-items: center;
  width: 100%;
  padding: var(--space-3, 12px) var(--space-2, 8px);
  font: inherit;
  text-align: left;
  cursor: pointer;
  background: none;
  border: 0;
  border-bottom: 1px solid var(--border-subtle);
}

.cc-row:hover {
  background: var(--divider-default);
}

.cc-row:focus-visible {
  outline: 2px solid var(--brand-ink);
  outline-offset: -2px;
}

.cc-row__name {
  min-width: 0;
}

.cc-row__meta {
  font-size: var(--el-font-size-small, 13px);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.cc-row__nums {
  display: flex;
  gap: var(--space-2, 8px);
  align-items: baseline;
  justify-content: flex-end;
  font-variant-numeric: tabular-nums;
}

.cc-row__pnl {
  min-width: 88px;
  text-align: right;
}

.cc-row__na {
  min-width: 48px;
  font-size: var(--el-font-size-small, 13px);
  color: var(--text-tertiary-ink);
  text-align: right;
}

.cc-row__post {
  min-width: 88px;
  font-size: var(--el-font-size-extra-small, 12px);
  color: var(--text-tertiary-ink);
  text-align: right;

  /* 「清仓后 -37.82%」是一个整体，折行会把标签与数字拆到两行（实测截图） */
  white-space: nowrap;
}

/* 窄屏：金额列折到第二行，名称与日期占满整行（1280 页面内嵌卡片也有 ~1100px 可用，
   真正会触发的是侧栏展开 / 分屏）。
   阈值取受管断点 `lg`（<1024px）而不是手写 900px：断点表只有 sm/md/lg/xl/2xl 五档，
   手写值会被 `guard_breakpoints.py` 拦，而 1024 这一档正是「侧栏展开后内容区开始挤」
   的位置——比 900 早收一点，观感是更宽松而不是更挤。 */
@include bp.below("lg") {
  .cc-row {
    grid-template-columns: minmax(0, 1fr);
  }

  .cc-row__nums {
    justify-content: flex-start;
  }

  .cc-row__pnl,
  .cc-row__na,
  .cc-row__post {
    min-width: 0;
    text-align: left;
  }
}
</style>
