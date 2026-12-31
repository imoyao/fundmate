<script setup lang="ts">
import { computed } from "vue";
import type { ManagerReviewConditionsBlock } from "@/api/products/managerDeep";

/**
 * 改判条件面板（S5）：只讲规则，不重放上方四张判据卡。
 *
 * 上调路径列「还差哪几条、未达阈值是什么」；下调路径用一句话给出档位下限，
 * 原始统计量（t 值、环境标签、样本池规模）收进默认折叠的明细，避免同一数组渲染两遍。
 */
const props = defineProps<{ block: ManagerReviewConditionsBlock | null }>();

const rawObserved = computed(() =>
  (props.block?.downgrade.signals ?? [])
    .map(sig => sig.observed)
    .filter((v): v is string => Boolean(v))
);
</script>

<template>
  <section v-if="block?.available" class="drev">
    <h4 class="drev__title">改判条件</h4>

    <details v-if="block.upgrade.target" class="drev__group" open>
      <summary class="drev__summary">
        <span class="drev__subtitle">
          上调至「{{ block.upgrade.target_label }}」还差
          {{ block.upgrade.still_needed }} 条
        </span>
      </summary>
      <ul class="drev__list">
        <li v-for="gap in block.upgrade.gaps" :key="gap.key" class="drev__row">
          <span class="drev__label">{{ gap.label }}</span>
          <span class="drev__detail">
            {{ gap.available ? gap.criterion : gap.reason }}
          </span>
        </li>
      </ul>
    </details>

    <p v-if="block.downgrade.note" class="drev__rule">
      {{ block.downgrade.note }}
    </p>

    <details v-if="rawObserved.length" class="drev__group">
      <summary class="drev__summary">
        <span class="drev__subtitle">判定明细（原始统计量）</span>
      </summary>
      <ul class="drev__list">
        <li v-for="(obs, i) in rawObserved" :key="i" class="drev__detail">
          {{ obs }}
        </li>
      </ul>
    </details>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.drev {
  padding: var(--space-4);
  margin-top: var(--space-3);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.drev__title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.drev__rule {
  margin: var(--space-3) 0 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.drev__group {
  padding-top: var(--space-2);
  margin-top: var(--space-3);
  border-top: 1px solid var(--border-light);
}

.drev__summary {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  align-items: baseline;
  cursor: pointer;
  list-style: none;

  &::-webkit-details-marker {
    display: none;
  }

  &::before {
    font-size: var(--text-small);
    color: var(--text-tertiary-ink);
    content: "▸";
    transition: transform 0.15s ease;
  }

  &:focus-visible {
    outline: 2px solid var(--brand-700);
    outline-offset: 2px;
    border-radius: var(--radius-sm, 4px);
  }
}

.drev__group[open] > .drev__summary::before {
  transform: rotate(90deg);
}

.drev__subtitle {
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.drev__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: 0;
  margin: var(--space-2) 0 0;
  list-style: none;
}

.drev__row {
  display: grid;
  grid-template-columns: 112px minmax(0, 1fr);
  gap: var(--space-2);
  font-size: var(--text-small);
}

.drev__label {
  color: var(--text-secondary);
}

.drev__detail {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}
</style>
