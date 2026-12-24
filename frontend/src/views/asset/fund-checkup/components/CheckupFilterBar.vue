<!--
  体检筛选栏：一级「持仓状态」走 SegmentedControl（多选一、带计数）；
  二级「关注标签」走水平滑动胶囊栏（role="group" + aria-pressed，多选切换）。
  语言对齐 design.md「Filter & Selection」与 RoadFilterBar 的二级胶囊。
-->
<script setup lang="ts">
import { computed } from "vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import type {
  CheckupLabelOption,
  CheckupSourceCounts,
  CheckupSourceFilter
} from "../checkupModel";

defineOptions({ name: "CheckupFilterBar" });

const props = defineProps<{
  source: CheckupSourceFilter;
  sourceCounts: CheckupSourceCounts;
  labelOptions: CheckupLabelOption[];
  selectedLabels: string[];
}>();

const emit = defineEmits<{
  (e: "change-source", value: CheckupSourceFilter): void;
  (e: "toggle-label", label: string): void;
}>();

const sourceOptions = computed(() => [
  { label: "全部", value: "all" as const, count: props.sourceCounts.all },
  {
    label: "持仓",
    value: "holding" as const,
    count: props.sourceCounts.holding
  },
  {
    label: "仅自选",
    value: "watch-only" as const,
    count: props.sourceCounts.watchOnly
  }
]);
</script>

<template>
  <div class="checkup-filters">
    <SegmentedControl
      :model-value="source"
      :options="sourceOptions"
      aria-label="持仓状态筛选"
      @change="emit('change-source', $event)"
    />

    <div
      v-if="labelOptions.length"
      class="checkup-filters__pills"
      role="group"
      aria-label="按关注标签筛选"
    >
      <button
        v-for="option in labelOptions"
        :key="option.label"
        type="button"
        class="checkup-filters__pill"
        :class="{ 'is-active': selectedLabels.includes(option.label) }"
        :aria-pressed="selectedLabels.includes(option.label)"
        @click="emit('toggle-label', option.label)"
      >
        {{ option.label }}
        <span class="checkup-filters__pill-count">{{ option.count }}</span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.checkup-filters {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

/* 二级筛选：水平滑动胶囊栏，严禁换行（design.md「Filter & Selection」）。 */
.checkup-filters__pills {
  display: flex;
  flex-wrap: nowrap;
  gap: 6px;
  align-items: center;
  padding-bottom: 2px;
  overflow-x: auto;
  scrollbar-width: thin;
}

.checkup-filters__pill {
  display: inline-flex;
  flex-shrink: 0;
  gap: 5px;
  align-items: center;
  height: 28px;
  padding: 0 12px;
  font: inherit;
  font-size: var(--text-label);
  color: var(--text-secondary);
  white-space: nowrap;
  cursor: pointer;
  background: var(--bg-soft);
  border: 1px solid transparent;
  border-radius: var(--radius-pill);
  transition:
    background-color 0.15s ease,
    color 0.15s ease,
    border-color 0.15s ease;
}

.checkup-filters__pill:hover {
  background: var(--bg-hover);
}

.checkup-filters__pill.is-active {
  color: var(--brand-700);
  background: var(--brand-100);
  border-color: var(--brand-400);
}

.checkup-filters__pill-count {
  font-family: var(--font-mono, monospace);
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.checkup-filters__pill.is-active .checkup-filters__pill-count {
  color: var(--brand-700);
}
</style>
