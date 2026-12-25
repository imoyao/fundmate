<script setup lang="ts">
// 交易流水 · 流水线视图（**按月**分组，月内一行一笔）。行的渲染在 `TransactionTimelineRow`。
//
// 设计 §五：桌面上一日通常只有一两笔，按日分组就是一屏空折叠头，节奏感被切碎。
// 月头 sticky + 月内合计（笔数 / 买入 / 卖出 / 净额），默认展开最近**两个有记录的**月。
//
// 滚动懒加载收在组件内部：容器随视图挂载/卸载，用模板 `@scroll` 就自动跟着生命周期走，
// 不必像原来那样在父层手动 addEventListener + watch(viewMode) 解绑重绑。
import { computed, ref, watch } from "vue";
import type { TransactionRecord } from "@/api/transactions";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import TransactionTimelineRow from "./TransactionTimelineRow.vue";
import TransactionEmptyState from "./TransactionEmptyState.vue";
import {
  groupByMonth,
  resolveOpenMonths,
  type MonthGroup
} from "./transactionListModel";

const props = defineProps<{
  transactions: TransactionRecord[];
  loading: boolean;
  loadingMore: boolean;
  hasMore: boolean;
  /** 正在定位轮次的行 id（父层持有）：只有那一行的入口按钮转 loading */
  resolvingId?: number | null;
  /** 行级编辑置灰判据（未归账本），与表格视图同一份 `transactionEditBlockReason` */
  editDisabledReason?: (row: TransactionRecord) => string;
}>();

const emit = defineEmits<{
  edit: [row: TransactionRecord];
  delete: [row: TransactionRecord];
  /** 卖出行点了「所属轮次」——定位与抽屉在父层（与表格视图同一份实现） */
  cycle: [row: TransactionRecord];
  "load-more": [];
}>();

const openMonths = ref<string[]>([]);
const scrollEl = ref<HTMLElement | null>(null);
/** 上一次首条 id：用于在「重置」（首条变了 / 长度变短）时回到默认展开，而非「加载更多」（追加）。 */
const prevFirstId = ref<number | null>(null);

const groups = computed(() => groupByMonth(props.transactions));

/**
 * 展开态：首次进入或**重置**（换筛选）回到「最近两月」；**加载更多**（追加同月数据）
 * 保留用户手动展开 / 折叠的状态——否则滑到底触发加载，刚才展开的那个月会被重新折叠，
 * 看起来就像「月份没了 / 数据没更新」（v1.3 修的感知 bug）。
 */
watch(
  () => props.transactions,
  (next, prev) => {
    const firstId = next[0]?.id ?? null;
    const isReset =
      !prev ||
      prev.length === 0 ||
      next.length < prev.length ||
      firstId !== prevFirstId.value;
    openMonths.value = resolveOpenMonths(
      openMonths.value,
      groups.value,
      isReset
    );
    prevFirstId.value = firstId;
  },
  { immediate: true, flush: "post" }
);

function isOpen(month: string): boolean {
  return openMonths.value.includes(month);
}

function toggle(month: string) {
  openMonths.value = isOpen(month)
    ? openMonths.value.filter(item => item !== month)
    : [...openMonths.value, month];
}

function sectionId(group: MonthGroup): string {
  return `txn-month-${group.month || "unknown"}`;
}

/** 触底 100px 内加载下一页（容器可滚时） */
function onScroll() {
  const el = scrollEl.value;
  if (!el || props.loadingMore || !props.hasMore) return;
  if (el.scrollTop + el.clientHeight + 100 >= el.scrollHeight) {
    emit("load-more");
  }
}

/**
 * 折叠态下容器高度不足、滚动条不出现，触底加载永远触不到——
 * 所以「加载更多」同时是可点按钮：折叠也能翻下一页（修 v1.3 后暴露的死路）。
 */
function onLoadMoreClick() {
  if (!props.hasMore || props.loadingMore) return;
  emit("load-more");
}
</script>

<template>
  <div
    ref="scrollEl"
    v-loading="loading"
    class="txn-timeline"
    @scroll="onScroll"
  >
    <!-- 空状态 -->
    <TransactionEmptyState v-if="transactions.length === 0 && !loading" />

    <section v-for="group in groups" :key="group.month || 'unknown'">
      <!-- 月头：sticky，点整行折叠。用原生 button 而不是 div＋@click——可聚焦、可回车、
           读屏能播报 aria-expanded，这三点加一堆兜底属性才追得上按钮。 -->
      <button
        type="button"
        class="txn-month__head"
        :aria-expanded="isOpen(group.month)"
        :aria-controls="sectionId(group)"
        @click="toggle(group.month)"
      >
        <span class="txn-month__label">{{ group.label }}</span>
        <span class="txn-month__summary">
          <span>{{ group.summary.count }} 笔</span>
          <span class="txn-month__metric">
            买入
            <MoneyDisplay
              :value="group.summary.buy"
              :show-sign="false"
              :auto-color="false"
              size="xs"
            />
          </span>
          <span class="txn-month__metric">
            卖出
            <MoneyDisplay
              :value="group.summary.sell"
              :show-sign="false"
              :auto-color="false"
              size="xs"
            />
          </span>
          <span class="txn-month__metric">
            净额
            <MoneyDisplay
              :value="group.summary.net"
              :auto-color="false"
              size="xs"
            />
          </span>
        </span>
        <span class="txn-month__caret" aria-hidden="true" />
      </button>

      <ul
        v-show="isOpen(group.month)"
        :id="sectionId(group)"
        class="txn-month__body"
      >
        <TransactionTimelineRow
          v-for="txn in group.records"
          :key="txn.id"
          :txn="txn"
          :resolving-id="resolvingId ?? null"
          :edit-disabled-reason="editDisabledReason"
          @edit="emit('edit', $event)"
          @delete="emit('delete', $event)"
          @cycle="emit('cycle', $event)"
        />
      </ul>
    </section>

    <!-- 加载更多：滚动到底（容器可滚时）与点击按钮（折叠不可滚时）都能触发——
         否则折叠态下内容没填满 75vh、滚动条不出现，触底加载就永远触不到。 -->
    <div v-if="hasMore" class="txn-timeline__more" aria-live="polite">
      <button
        v-if="!loadingMore"
        type="button"
        class="txn-timeline__load-btn"
        @click="onLoadMoreClick"
      >
        加载更多数据
      </button>
      <span v-else class="txn-timeline__loading">
        <span class="txn-timeline__spinner" aria-hidden="true" />
        <span>加载中…</span>
      </span>
    </div>
    <div v-else-if="transactions.length > 0" class="txn-timeline__end">
      已经到底了
    </div>
  </div>
</template>

<style scoped>
.txn-timeline {
  max-height: 75vh;
  padding: var(--space-1) 0 var(--space-3);
  overflow-y: auto;
}

.txn-timeline__more {
  display: flex;
  justify-content: center;
  padding: var(--space-3) 0 var(--space-4);
  text-align: center;
}

/* 折叠态下触底加载触不到，按钮是唯一的翻页入口——所以它是真按钮：
   可聚焦、可回车、读屏播报，而不是一段装饰文字。
   文字色按 design.md 用 --color-primary-ink（主色文字级，白底 6.14:1），不改成白字。
   胶囊形态沿用本项目「加载更多」既有语言；描边用同色主色文字级(6.14:1)，
   替代原先 --border-light(1.19:1)——后者在暖白页面上轮廓融进背景、看不出可点。 */
.txn-timeline__load-btn {
  padding: 6px 16px;
  font-size: var(--text-label);
  color: var(--color-primary-ink);
  cursor: pointer;
  background: var(--bg-card);
  border: 1px solid var(--color-primary-ink);
  border-radius: var(--radius-button);
  transition:
    background 0.15s ease,
    border-color 0.15s ease;
}

.txn-timeline__load-btn:hover {
  background: var(--bg-soft);
  border-color: var(--color-primary);
}

.txn-timeline__load-btn:focus-visible {
  outline: 2px solid var(--color-primary-ink);
  outline-offset: 2px;
}

.txn-timeline__loading {
  display: inline-flex;
  gap: 8px;
  align-items: center;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 旋转环：纯 CSS，不用图标字体（emoji / 图标字体当 loading 是明令禁止的）。
   给「无限加载」明确的视觉反馈——否则触底后没动静会像卡死。 */
.txn-timeline__spinner {
  width: 14px;
  height: 14px;
  border: 2px solid var(--border-light);
  border-top-color: var(--color-primary-ink);
  border-radius: 50%;
  animation: txn-spin 0.7s linear infinite;
}

.txn-timeline__end {
  padding: var(--space-4) 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  text-align: center;
}

@keyframes txn-spin {
  to {
    transform: rotate(360deg);
  }
}

.txn-month + .txn-month {
  margin-top: var(--space-1);
  border-top: 1px solid var(--border-light);
}

/* 月头 sticky：滚动时当前月始终可见，回答「我现在看的是哪个月」 */
.txn-month__head {
  position: sticky;
  top: 0;
  z-index: 1;
  display: flex;
  gap: var(--space-3);
  align-items: baseline;
  width: 100%;
  padding: 12px var(--space-compact);
  font: inherit;
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
  background: var(--bg-page);
  border: none;
  border-bottom: 1px solid var(--border-light);
}

.txn-month__head:hover {
  background: var(--bg-soft);
}

.txn-month__head:focus-visible {
  outline: 2px solid var(--color-primary-ink);
  outline-offset: -2px;
}

.txn-month__label {
  flex: none;
  font-size: var(--text-small);
  font-weight: 600;
}

.txn-month__summary {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 14px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.txn-month__metric {
  display: inline-flex;
  gap: 4px;
  align-items: baseline;
}

/* 折叠指示：纯 CSS 三角，不用图标字体（emoji 当图标是明令禁止的）。 */
.txn-month__caret {
  width: 0;
  height: 0;
  margin-left: auto;
  border-top: 5px solid var(--text-tertiary-ink);
  border-right: 4px solid transparent;
  border-left: 4px solid transparent;
  transition: transform 200ms ease-out;
}

.txn-month__head[aria-expanded="false"] .txn-month__caret {
  transform: rotate(-90deg);
}

.txn-month__body {
  padding: 0 0 var(--space-1);
  margin: 0;
  list-style: none;
}

/* 减少动效偏好：压到 0.01ms 而不是删掉过渡——直接删会让状态切换在某些浏览器里跳变 */
@media (prefers-reduced-motion: reduce) {
  .txn-month__caret {
    transition-duration: 0.01ms;
  }

  .txn-timeline__spinner {
    animation-duration: 0.01ms;
  }
}
</style>
