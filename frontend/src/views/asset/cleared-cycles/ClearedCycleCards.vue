<!--
  ClearedCycleCards · 清仓轮次的月度卡片流

  与复盘页的 `ClearedCyclesTable` 是**同一份数据的两种读法**，不是两套口径：
  - 表格（复盘页）：横向比大小、排序、分页，回答「哪些轮赚得最多」；
  - 卡片（账户详情页 / 产品详情页）：纵向看时间，回答「这个账户/这只标的什么时候
    清过仓、那一轮赚了多少」。

  卡片这边**按月分批 + 按月折叠**（不是按行分页，见 `clearedCycleWindow.ts` 文件头）：
  一次铺开等于铺开这个账户的全部历史——账户 12 实测 193 轮 / 43 个月 ≈ 30 屏，
  页尾区块会把页面撑成没有尽头。默认只出最近 6 个月、只展开最近 1 个月，
  底部按钮按月追加。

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
              <!-- 市场徽标（源 CNB #1684 四轮）：与明细表同源数据 ⇒ 判据成立 -->
              <ProductDisplay
                compact
                :name="cycle.name || ''"
                :symbol="cycle.symbol || ''"
                :badge="marketBadgeOf({ symbol: cycle.symbol })"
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

    <ClearedCycleMonth
      v-for="group in visibleGroups"
      :key="group.key"
      :group="group"
      :expanded="expandedKeys.has(group.key)"
      @toggle="onToggleMonth"
      @select="emit('select', $event)"
    />

    <div v-if="remainingMonths" class="cc-cards__more">
      <button type="button" class="cc-cards__more-btn" @click="showNextBatch">
        显示更早的 {{ nextBatchMonths }} 个月
      </button>
      <span class="cc-cards__more-note">
        还有 {{ remainingMonths }} 个月 · {{ remainingCycles }} 轮未显示
      </span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import { marketBadgeOf } from "@/utils/marketBadge";
import { formatQuantity } from "@/utils/format";
import { groupCyclesByMonth } from "./clearedCycleGroups";
import ClearedCycleMonth from "./ClearedCycleMonth.vue";
import {
  MONTH_BATCH_SIZE,
  defaultExpandedKeys,
  remainingCycleCount,
  remainingMonthCount,
  takeMonths,
  toggleExpanded
} from "./clearedCycleWindow";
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

const allGroups = computed(() => groupCyclesByMonth(props.cycles));
const visibleCount = ref(MONTH_BATCH_SIZE);
const expandedKeys = ref<Set<string>>(new Set());

/**
 * 换数据（切范围档位 / 换账户）⇒ 分批与展开都重置到默认。
 *
 * 不重置会有两种错：① 上一档「已显示到第 24 个月」的计数套到只有 3 个月的新数据上，
 * 底部按钮直接消失、用户以为筛选坏了；② 展开记忆按 key 命中，新范围里同一个
 * 月份自动摊开，看起来像没生效。
 */
watch(
  allGroups,
  groups => {
    visibleCount.value = MONTH_BATCH_SIZE;
    expandedKeys.value = defaultExpandedKeys(groups);
  },
  { immediate: true }
);

const visibleGroups = computed(() =>
  takeMonths(allGroups.value, visibleCount.value)
);
const remainingMonths = computed(() =>
  remainingMonthCount(allGroups.value, visibleCount.value)
);
const remainingCycles = computed(() =>
  remainingCycleCount(allGroups.value, visibleCount.value)
);
/** 最后一批可能不足 6 个月，按钮文案要按实际剩余数说，不能一律写 6 */
const nextBatchMonths = computed(() =>
  Math.min(MONTH_BATCH_SIZE, remainingMonths.value)
);

const onToggleMonth = (key: string) => {
  expandedKeys.value = toggleExpanded(expandedKeys.value, key);
};

const showNextBatch = () => {
  visibleCount.value += MONTH_BATCH_SIZE;
};

/** 同一标的可有多轮，键必须带 cycle_number，否则 v-for 会复用错行 */
const rowKey = (cycle: ClearedCycle): string =>
  `${cycle.identity || cycle.symbol}#${cycle.cycle_number}`;
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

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

.cc-cards__list {
  padding: 0;
  margin: 0;
  list-style: none;
}

/* 还有更早的月份：按钮靠左、剩余量靠右说明，整行不抢视觉（它是页尾最后一项） */
.cc-cards__more {
  display: flex;
  gap: var(--space-2, 8px);
  align-items: baseline;
  padding-top: var(--space-2, 8px);
}

.cc-cards__more-btn {
  padding: var(--space-1, 4px) var(--space-3, 12px);
  font: inherit;
  font-size: var(--el-font-size-small, 13px);
  color: var(--brand-ink);
  cursor: pointer;
  background: none;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-button);
}

.cc-cards__more-btn:hover {
  background: var(--divider-default);
}

.cc-cards__more-note {
  font-size: var(--el-font-size-extra-small, 12px);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.cc-row {
  display: grid;

  /* 与 ClearedCycleMonth 的同行规则保持一致（两处各自持有自己的行样式）：
     数字组加宽到 264px，避免「已落袋 · 剩余 N 份」与金额挤在一起折行。 */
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

.cc-row__hint {
  font-size: var(--el-font-size-extra-small, 12px);
  color: var(--text-tertiary-ink);
}

/* 「进行中」那段的行也用 `.cc-row`，窄屏一样要折行：这条与 `ClearedCycleMonth.vue`
   末尾的同名规则是一对（两处各自持有自己的行样式，不跨组件共享 scoped 样式）；
   改一处记得改另一处，否则「进行中」在窄屏会比月度行多出一列错位。 */
@include bp.below("lg") {
  .cc-row {
    grid-template-columns: minmax(0, 1fr);
  }

  .cc-row__nums {
    justify-content: flex-start;
  }

  .cc-row__pnl {
    min-width: 0;
    text-align: left;
  }
}
</style>
