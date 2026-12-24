<template>
  <!--
    抽屉的紧凑数值 / 事实条：账本已移到头部，这里只留差异数值或关键事实（份额、税额等），
    无有效内容时整块不渲染，把空间让给「投资轨迹」。
  -->
  <section v-if="visible" class="recon-context">
    <dl v-if="numbers" class="recon-context__grid">
      <div class="recon-context__cell">
        <dt>{{ DISC_COLUMN_LABELS.expected }}</dt>
        <dd>{{ reconQuantity(numbers.expected) }}</dd>
      </div>
      <div class="recon-context__cell">
        <dt>{{ DISC_COLUMN_LABELS.actual }}</dt>
        <dd>{{ reconQuantity(numbers.actual) }}</dd>
      </div>
      <div class="recon-context__cell">
        <dt>{{ DISC_COLUMN_LABELS.diff }}</dt>
        <dd :class="{ 'is-diff': numbers.diff !== 0 }">
          {{ reconQuantity(numbers.diff) }}
        </dd>
      </div>
      <div v-if="whenLabel" class="recon-context__cell">
        <dt>发现时间</dt>
        <dd>{{ whenLabel }}</dd>
      </div>
    </dl>

    <ul v-else-if="facts.length" class="recon-context__facts">
      <li v-for="(fact, i) in facts" :key="`${i}-${fact}`">{{ fact }}</li>
    </ul>

    <p v-if="showLedgerWarn" class="recon-context__warn">
      这条记录还没归到任何账本，账本详情页里看不到它。先归置账本，再回来核对。
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { formatDate } from "@/utils/date";
import { DISC_COLUMN_LABELS } from "../utils/reconLabels";
import { reconLedgerRef } from "../utils/reconDrawer";
import { reconQuantity } from "../utils/reconDisplay";
import type { ReconQueueItem } from "../utils/reconQueue";

defineOptions({ name: "ReconContextPanel" });

const props = defineProps<{
  item: ReconQueueItem | null;
}>();

/** 仅差异类有待对照的原始数值；其余待办用 facts 紧凑展示关键事实 */
const numbers = computed(() => {
  const item = props.item;
  if (!item || item.payload.kind !== "discrepancy") return null;
  const row = item.payload.row;
  if (row.expected_value == null || row.actual_value == null) return null;
  return {
    expected: row.expected_value,
    actual: row.actual_value,
    diff: row.diff,
    when: row.first_detected_at
  };
});

const facts = computed(() => props.item?.facts ?? []);

const showLedgerWarn = computed(() => {
  const item = props.item;
  if (!item || item.state === "done") return false;
  const ref = reconLedgerRef(item.payload);
  return !!ref && ref.ledgerId == null && !ref.ledgerName;
});

const visible = computed(
  () => !!numbers.value || facts.value.length > 0 || showLedgerWarn.value
);

const whenLabel = computed(() => {
  const raw = numbers.value?.when;
  if (!raw) return "";
  const value = formatDate(raw);
  return value === "--" ? "" : value;
});
</script>

<style scoped>
.recon-context {
  padding: var(--space-compact) var(--space-standard);
  margin-bottom: var(--space-standard);
  background: var(--bg-soft);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
}

.recon-context__grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: var(--space-2);
  margin: 0;
}

.recon-context__cell {
  min-width: 0;
  padding: 8px 10px;
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.recon-context__cell dt {
  margin-bottom: 4px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.recon-context__cell dd {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.recon-context__cell dd.is-diff {
  color: var(--color-danger);
}

.recon-context__facts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 0;
  margin: 0;
  list-style: none;
}

.recon-context__facts li {
  padding: 2px 8px;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.recon-context__warn {
  margin: 10px 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--color-warning-ink);
}
</style>
