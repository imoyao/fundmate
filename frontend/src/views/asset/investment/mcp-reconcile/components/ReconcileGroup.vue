<!--
  对账差异分组（#3328）：一类状态一组，组内逐条「上游 vs 本地」，行可点进账本核对。

  与弹窗版（ReconcileRowList）的差别只有三处，都在这一轮重做的理由里：
  1. **可折叠**：一致项可能有几十条，默认收起；有差异的组默认展开前几条。
  2. **行是链接**：整行跳账本详情（`/asset/ledgers/:id`）——用户看完差异的下一步
     一定是「去账本里核对」，此前只能关掉弹窗自己找。用 `<router-link>` 而不是
     `div@click`：键盘可达、可新开标签，也绕开 `guard_a11y_interaction` 那条判据。
  3. 不写库：本组件没有任何提交动作，对账只读（后端 `wrote=false`）。
-->
<template>
  <section class="recon-group" :class="`recon-group--${group.priority}`">
    <h3 class="recon-group__title">
      <span class="recon-group__badge">{{ priorityLabel }}</span>
      <span>{{ group.title }}</span>
      <span class="recon-group__count">{{ group.rows.length }}</span>
    </h3>
    <p class="recon-group__hint">{{ group.hint }}</p>

    <!-- 一致项不是待办：收成一行摘要，不给展开（UX 重做） -->
    <p v-if="group.priority === 'none'" class="recon-group__summary">
      {{ group.rows.length }} 笔一致（数量与成本都在容差内，无需处理）
    </p>

    <ul v-else-if="visibleRows.length" class="recon-list">
      <li v-for="row in visibleRows" :key="`${row.code}:${row.status}`">
        <router-link class="recon-row" :to="ledgerLink">
          <span class="recon-row__asset">
            <span class="recon-row__name">{{ row.name || "—" }}</span>
            <span class="recon-row__code">{{ row.code }}</span>
          </span>
          <span class="recon-row__sides">
            <span class="recon-row__side">
              <span class="recon-row__tag">上游</span>
              {{ upstreamSideText(row) }}
            </span>
            <span class="recon-row__arrow" aria-hidden="true">→</span>
            <span class="recon-row__side">
              <span class="recon-row__tag">本地</span>
              {{ localSideText(row) }}
            </span>
          </span>
          <span class="recon-row__tail">
            <span class="recon-row__delta" :class="`is-${deltaTone(row)}`">
              {{ deltaText(row) }}
            </span>
            <span class="recon-row__action">去核对</span>
          </span>
        </router-link>
      </li>
    </ul>

    <el-button
      v-if="hiddenCount > 0"
      link
      type="primary"
      class="recon-group__more"
      @click="expanded = true"
    >
      查看其余 {{ hiddenCount }} 条
    </el-button>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import type { ReconcileGroupDef } from "../reconcileGroups";
import {
  deltaText,
  deltaTone,
  localSideText,
  upstreamSideText
} from "../reconcileRowText";

defineOptions({ name: "McpReconcileGroup" });

const props = defineProps<{
  group: ReconcileGroupDef;
  /** 行点进去看的账本（对账的另一半就是它） */
  ledgerId: number;
}>();

/**
 * 展示密度按优先级分档：
 * - first/check：≤8 条全展开（真待办要看得见）
 * - low（成本差）：只露 1 条——上游成本常含费用，展开 7 条会把真差异顶出屏幕
 * - none（一致）：0 条，模板走摘要行
 */
const LIMITS: Record<string, number> = {
  first: 8,
  check: 8,
  low: 1,
  none: 0
};

const expanded = ref(false);

const priorityLabel = computed(
  () =>
    ({
      first: "先处理",
      check: "待核对",
      low: "通常无需处理",
      none: "无需处理"
    })[props.group.priority]
);

const limit = computed(() => LIMITS[props.group.priority] ?? 8);

const visibleRows = computed(() =>
  expanded.value ? props.group.rows : props.group.rows.slice(0, limit.value)
);

const hiddenCount = computed(() =>
  expanded.value ? 0 : props.group.rows.length - limit.value
);

const ledgerLink = computed(() => ({
  name: "LedgerDetail",
  params: { id: String(props.ledgerId) }
}));
</script>

<style scoped>
.recon-group + .recon-group {
  margin-top: var(--space-5);
}

/* 优先级只由徽标文字表达（双通道里的颜色通道是冗余，且要跟 danger/warning 语义抢注意力）。
   first/check 的徽标保留语义配色，组本身不再挂色条。 */
.recon-group__title {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  margin: 0 0 var(--space-1);
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.recon-group__badge {
  padding: 1px var(--space-1);
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-tertiary-ink);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-sm);
}

.recon-group--first .recon-group__badge {
  color: var(--color-danger-ink);
  background-color: var(--color-danger-10);
}

.recon-group--check .recon-group__badge {
  color: var(--color-warning-ink);
  background-color: var(--color-warning-20);
}

.recon-group__count {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.recon-group__hint {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.recon-group__summary {
  padding: var(--space-2) var(--space-3);
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.recon-list {
  padding: 0;
  margin: 0;
  overflow: hidden;
  list-style: none;
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.recon-row {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(0, 2fr) auto;
  gap: var(--space-3);
  align-items: baseline;
  padding: var(--space-2) var(--space-3);
  color: inherit;
  text-decoration: none;
}

.recon-row:hover,
.recon-row:focus-visible {
  background-color: var(--bg-hover);
}

.recon-row__asset {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
  min-width: 0;
}

.recon-row__name {
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-primary);
}

.recon-row__code {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.recon-row__sides {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
  min-width: 0;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.recon-row__tag {
  margin-right: var(--space-1);
  color: var(--text-tertiary-ink);
}

.recon-row__arrow {
  color: var(--text-tertiary-ink);
}

.recon-row__tail {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: flex-end;
}

.recon-row__delta {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
}

.recon-row__delta.is-warn {
  color: var(--color-warning-ink);
}

.recon-row__delta.is-muted {
  color: var(--text-tertiary-ink);
}

.recon-row__action {
  font-size: var(--text-label);
  color: var(--color-info-ink);
}

.recon-group__more {
  margin-top: var(--space-2);
}

/* breakpoint-allow: 三列（标的｜上游→本地｜差异+去核对）收单列的布局级阈值，900 不在断点表；映射 lg(1024) 会让 901–1024 过早折行 */
@media (width <= 900px) {
  .recon-row {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-1);
  }

  .recon-row__tail {
    justify-content: flex-start;
  }
}
</style>
