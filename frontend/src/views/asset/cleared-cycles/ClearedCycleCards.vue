<!--
  ClearedCycleCards · 清仓轮次的月度卡片流

  与复盘页的 `ClearedCyclesTable` 是**同一份数据的两种读法**，不是两套口径：
  - 表格（复盘页）：横向比大小、排序、分页，回答「哪些轮赚得最多」；
  - 卡片（账户详情页 / 产品详情页）：纵向看时间，回答「这个账户/这只标的什么时候
    清过仓、那一轮赚了多少」。
  所以这里刻意**不提供排序与分页**——想排序请去复盘页，重复做两套只会让两处的
  默认排序各自漂移。

  进行中的轮次（`openCycles`）单独一段置顶、默认折叠：
  - 置顶：它是「当前」状态，时间上最近；
  - 折叠：它不进汇总（`summary` 只算已关闭轮次），展开后若与下面的月度合计并排，
    用户会把两笔数加起来，而那本来就对不上；
  - 只收「卖过但没卖完」的轮次（后端 `include_open` 已过滤），从没卖过的纯持仓
    属于持仓页，不在这里出现。
-->
<template>
  <div class="cc-cards">
    <section v-if="openCycles.length" class="cc-cards__open">
      <button
        type="button"
        class="cc-cards__open-head"
        :aria-expanded="openExpanded"
        @click="openExpanded = !openExpanded"
      >
        <span class="cc-cards__open-title">
          进行中 {{ openCycles.length }} 轮（未结算）
        </span>
        <span class="cc-cards__open-note">减过仓但没卖完，不计入汇总</span>
        <IconifyIconOffline
          :icon="openExpanded ? 'ep:arrow-up' : 'ep:arrow-down'"
          class="cc-cards__chevron"
        />
      </button>

      <ul v-show="openExpanded" class="cc-cards__list">
        <li v-for="cycle in openCycles" :key="rowKey(cycle)">
          <button type="button" class="cc-row" @click="emit('select', cycle)">
            <span class="cc-row__name">
              <ProductDisplay
                compact
                :name="cycle.name || ''"
                :symbol="cycle.symbol || ''"
              />
            </span>
            <span class="cc-row__meta">
              {{ cycle.first_buy_date || "--" }} 建仓 · 第
              {{ cycle.cycle_number }} 轮
            </span>
            <span class="cc-row__nums">
              <span class="cc-row__pnl">
                <MoneyDisplay
                  :value="cycle.realized_pnl"
                  show-sign
                  auto-color
                />
              </span>
              <span class="cc-row__hint">
                已落袋 · 剩余 {{ formatQuantity(cycle.open_shares ?? 0) }} 份
              </span>
            </span>
          </button>
        </li>
      </ul>
    </section>

    <section v-for="group in groups" :key="group.key" class="cc-cards__month">
      <header class="cc-cards__month-head">
        <span class="cc-cards__month-label">{{ group.label }}</span>
        <MoneyDisplay :value="group.totalPnl" show-sign auto-color size="sm" />
        <span v-if="group.unknownCount" class="cc-cards__month-note">
          {{ group.unknownCount }} 轮不可算，未计入合计
        </span>
      </header>

      <ul class="cc-cards__list">
        <li v-for="cycle in group.cycles" :key="rowKey(cycle)">
          <button type="button" class="cc-row" @click="emit('select', cycle)">
            <span class="cc-row__name">
              <ProductDisplay
                compact
                :name="cycle.name || ''"
                :symbol="cycle.symbol || ''"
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
                <MoneyDisplay
                  :value="cycle.realized_pnl"
                  show-sign
                  auto-color
                />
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
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import RiseFallText from "@/components/RiseFallText/index.vue";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import { formatQuantity } from "@/utils/format";
import { groupCyclesByMonth } from "./clearedCycleGroups";
import type { ClearedCycle } from "@/api/summary";

defineOptions({ name: "ClearedCycleCards" });

const props = withDefaults(
  defineProps<{
    cycles: ClearedCycle[];
    /** 进行中但已减过仓的轮次（后端 `open_cycles`）；不传 = 整段不渲染 */
    openCycles?: ClearedCycle[];
  }>(),
  { openCycles: () => [] }
);

const emit = defineEmits<{
  select: [cycle: ClearedCycle];
}>();

/** 默认折叠：它不进汇总，展开与否不影响用户对「清仓赚了多少」的判断 */
const openExpanded = ref(false);

const groups = computed(() => groupCyclesByMonth(props.cycles));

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
   `scripts/guard_breakpoints.py` 会拦。见文件末尾「窄屏」那处。 */

.cc-cards {
  display: flex;
  flex-direction: column;
  gap: var(--space-4, 16px);
}

/* 进行中：与月度分组视觉上分开（左侧色条 + 浅底），避免被读成「某个月的数据」 */
.cc-cards__open {
  background: var(--brand-100, #fff5f3);
  border-left: 2px solid var(--brand-ink);
  border-radius: var(--radius-sm);
}

.cc-cards__open-head {
  display: flex;
  gap: var(--space-2, 8px);
  align-items: baseline;
  width: 100%;
  padding: var(--space-3, 12px) var(--space-3, 12px);
  font: inherit;
  text-align: left;
  cursor: pointer;
  background: none;
  border: 0;
}

.cc-cards__open-title {
  font-size: var(--el-font-size-base, 14px);
  font-weight: 500;
  color: var(--text-primary);
}

.cc-cards__open-note {
  font-size: var(--el-font-size-small, 13px);
  color: var(--text-tertiary-ink);
}

.cc-cards__chevron {
  margin-left: auto;
  color: var(--text-tertiary-ink);
}

.cc-cards__month-head {
  display: flex;
  gap: var(--space-2, 8px);
  align-items: baseline;
  padding: 0 0 var(--space-2, 8px);
  border-bottom: 1px solid var(--divider-default);
}

.cc-cards__month-label {
  font-size: var(--el-font-size-base, 14px);
  font-weight: 500;
  color: var(--text-primary);
}

.cc-cards__month-note {
  font-size: var(--el-font-size-extra-small, 12px);
  color: var(--text-tertiary-ink);
}

.cc-cards__list {
  padding: 0;
  margin: 0;
  list-style: none;
}

.cc-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 132px 232px;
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
}

.cc-row__hint {
  font-size: var(--el-font-size-extra-small, 12px);
  color: var(--text-tertiary-ink);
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
