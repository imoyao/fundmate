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
  <section class="recon-group">
    <h3 class="recon-group__title">
      <span>{{ group.title }}</span>
      <span class="recon-group__count">{{ group.rows.length }}</span>
    </h3>
    <p class="recon-group__hint">{{ group.hint }}</p>

    <ul v-if="visibleRows.length" class="recon-list">
      <li v-for="row in visibleRows" :key="`${row.code}:${row.status}`">
        <router-link class="recon-row" :to="ledgerLink">
          <span class="recon-row__head">
            <span class="recon-row__name">{{ row.name || "—" }}</span>
            <span class="recon-row__code">{{ row.code }}</span>
            <span class="recon-row__delta" :class="`is-${deltaTone(row)}`">
              {{ deltaText(row) }}
            </span>
          </span>
          <span class="recon-row__sides">
            <span class="recon-row__side">
              <span class="recon-row__tag">上游</span>
              {{ sideText(row.upstream?.quantity, row.upstream?.costPrice) }}
            </span>
            <span class="recon-row__side">
              <span class="recon-row__tag">本地</span>
              {{ sideText(row.local?.quantity, row.local?.avgPrice) }}
            </span>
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
      展开全部 {{ group.rows.length }} 条（还有 {{ hiddenCount }} 条）
    </el-button>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import type { ReconcileGroupDef } from "../reconcileGroups";
import { deltaText, deltaTone, sideText } from "../reconcileRowText";

defineOptions({ name: "McpReconcileGroup" });

const props = defineProps<{
  group: ReconcileGroupDef;
  /** 行点进去看的账本（对账的另一半就是它） */
  ledgerId: number;
}>();

/** 一致项默认全收起：它们不是待办，展开只会把真差异顶到屏幕外 */
const COLLAPSED_LIMIT = 8;

const expanded = ref(false);

const limit = computed(() =>
  props.group.status === "match" ? 0 : COLLAPSED_LIMIT
);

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

.recon-group__title {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  margin: 0 0 var(--space-1);
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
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

.recon-list {
  padding: 0;
  margin: 0;
  overflow: hidden;
  list-style: none;
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.recon-row {
  display: block;
  padding: var(--space-2) var(--space-3);
  color: inherit;
  text-decoration: none;
}

.recon-row:hover,
.recon-row:focus-visible {
  background-color: var(--bg-hover);
}

.recon-row__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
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

.recon-row__delta {
  margin-left: auto;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
}

.recon-row__delta.is-warn {
  color: var(--color-warning-ink);
}

.recon-row__delta.is-muted {
  color: var(--text-tertiary-ink);
}

.recon-row__sides {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-top: 2px;
}

.recon-row__side {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.recon-row__tag {
  margin-right: var(--space-1);
  color: var(--text-tertiary-ink);
}

.recon-group__more {
  margin-top: var(--space-2);
}
</style>
