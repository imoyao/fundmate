<script setup lang="ts">
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerReviewConditionsBlock } from "@/api/products/managerDeep";

/**
 * 改判条件面板（S5）。
 *
 * ## 为什么不是再给一句结论
 *
 * 结论带回答「现在是什么跟踪强度」，这一块回答「**什么条件下我会改看**」。
 * 所有条件直接复用结论层的四条判据与实测值，不另设阈值、不另算指标；
 * 词表只说跟踪强度，绝不出现买卖动作词。
 *
 * 缺口分两类：可评估但不满足（有实测值）、待数据接入（有原因）。
 * 两者都列出来，用户才知道「还差哪几条」以及「哪几条根本还没法判」。
 */
defineProps<{ block: ManagerReviewConditionsBlock | null }>();
</script>

<template>
  <section v-if="block?.available" class="drev">
    <h4 class="drev__title">
      改判条件
      <BasisTip
        v-if="block.basis"
        :text="block.basis"
        aria-label="改判条件口径说明"
      />
    </h4>
    <p class="drev__coverage">
      当前「{{ block.current_label || "未给结论" }}」· {{ block.coverage }}。
      {{ block.upgrade.note }}
    </p>

    <div v-if="block.upgrade.target" class="drev__group">
      <p class="drev__subtitle">
        上调至「{{ block.upgrade.target_label }}」的缺口
      </p>
      <ul class="drev__list">
        <li v-for="gap in block.upgrade.gaps" :key="gap.key" class="drev__row">
          <span class="drev__mark">{{ gap.available ? "✗" : "—" }}</span>
          <span class="drev__label">{{ gap.label }}</span>
          <span class="drev__detail">
            {{ gap.available ? gap.observed || gap.criterion : gap.reason }}
          </span>
        </li>
      </ul>
    </div>

    <div v-if="block.downgrade.signals.length" class="drev__group">
      <p class="drev__subtitle">需要复核的信号（当前已满足，翻转即改判）</p>
      <ul class="drev__list">
        <li
          v-for="sig in block.downgrade.signals"
          :key="sig.key"
          class="drev__row"
        >
          <span class="drev__mark is-pass">✓</span>
          <span class="drev__label">{{ sig.label }}</span>
          <span class="drev__detail">{{ sig.observed || sig.criterion }}</span>
        </li>
      </ul>
      <p class="drev__hint">{{ block.downgrade.note }}</p>
    </div>

    <p v-if="block.anchor_note" class="drev__hint">{{ block.anchor_note }}</p>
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
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  margin: 0 0 var(--space-1);
  font-size: var(--text-label);
  color: var(--text-primary);
}

.drev__coverage,
.drev__hint {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.drev__hint {
  margin-top: var(--space-2);
  color: var(--text-tertiary-ink);
}

.drev__group {
  margin-top: var(--space-3);
}

.drev__subtitle {
  margin: 0 0 var(--space-1);
  font-size: var(--text-small);
  color: var(--text-primary);
}

.drev__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: 0;
  margin: 0;
  list-style: none;
}

.drev__row {
  display: grid;
  grid-template-columns: 16px 112px minmax(0, 1fr);
  gap: var(--space-2);
  font-size: var(--text-small);
}

.drev__mark {
  color: var(--color-fall-ink);
  text-align: center;
}

.drev__mark.is-pass {
  color: var(--color-rise-ink);
}

.drev__label {
  color: var(--text-secondary);
}

.drev__detail {
  color: var(--text-tertiary-ink);
}
</style>
