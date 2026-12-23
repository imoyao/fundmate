<!--
  两位经理代表作的重仓重叠（#1945）：沿用 holding_overlap 口径（full 优先、basis 不混算）。

  并不同屏画 jaccard / weighted 两个口径的「胜出」——两个口径说的事不同（重合了几只股票 vs
  重合了多少仓位），这里分别给数值 + 共同重仓前几名，**不做排序/结论**。
-->
<script setup lang="ts">
import { computed } from "vue";
import { overlapSummary } from "./managerCompareModel";
import type {
  ManagerCompareColumn,
  ManagerOverlapPair
} from "@/api/products/managerCompare";

defineOptions({ name: "ManagerCompareOverlap" });

const props = defineProps<{
  managers: ManagerCompareColumn[];
  overlaps: ManagerOverlapPair[];
}>();

const nameByCode = computed(() => {
  const map: Record<string, string> = {};
  for (const manager of props.managers) map[manager.mgr_code] = manager.name;
  return map;
});

const rows = computed(() =>
  props.overlaps.map(pair => ({
    key: `${pair.mgr_code_a}|${pair.mgr_code_b}`,
    left: nameByCode.value[pair.mgr_code_a] ?? pair.mgr_code_a,
    right: nameByCode.value[pair.mgr_code_b] ?? pair.mgr_code_b,
    summary: overlapSummary(pair)
  }))
);
</script>

<template>
  <section class="mc-overlap">
    <h4 class="mc-overlap__title">代表作重仓重叠</h4>
    <ul class="mc-overlap__list">
      <li v-for="row in rows" :key="row.key" class="mc-overlap__row">
        <p class="mc-overlap__pair">{{ row.left }} × {{ row.right }}</p>
        <p v-if="row.summary.available" class="mc-overlap__text">
          {{ row.summary.text }}
        </p>
        <p v-else class="mc-overlap__reason">{{ row.summary.reason }}</p>
        <ul
          v-if="row.summary.commonHoldings.length"
          class="mc-overlap__holdings"
        >
          <li
            v-for="holding in row.summary.commonHoldings"
            :key="holding.name"
            class="mc-overlap__holding"
          >
            <span class="mc-overlap__holding-name">{{ holding.name }}</span>
            <span class="mc-overlap__holding-ratio"
              >{{ holding.ratioA }} / {{ holding.ratioB }}</span
            >
          </li>
        </ul>
      </li>
    </ul>
  </section>
</template>

<style lang="scss" scoped>
.mc-overlap {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.mc-overlap__title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.mc-overlap__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: 0;
  margin: 0;
  list-style: none;
}

.mc-overlap__pair {
  margin: 0 0 var(--space-1);
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-primary);
}

.mc-overlap__text,
.mc-overlap__reason {
  margin: 0;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.mc-overlap__reason {
  color: var(--text-tertiary-ink);
}

.mc-overlap__holdings {
  padding: 0;
  margin: var(--space-1) 0 0;
  list-style: none;
}

.mc-overlap__holding {
  display: flex;
  justify-content: space-between;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.mc-overlap__holding-ratio {
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}
</style>
