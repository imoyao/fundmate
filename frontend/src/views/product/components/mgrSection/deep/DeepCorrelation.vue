<script setup lang="ts">
import { computed } from "vue";
import type { ManagerCorrelationBlock } from "@/api/products";
import { corrCellText, corrTone, corrToneLabel } from "../deepModel";

/**
 * 在管基金同质度（相关系数）。
 *
 * **相关性是强度不是好坏**：0.95 不等于「好」，0.4 也不等于「差」。
 * 三种解读完全不同——高度同质（买一只就够）、部分重叠（同框架不同权重）、
 * 差异明显（可能真多策略，也可能挂名，要结合任职日期）。故这一块用墨色递进，
 * **不涂涨跌红绿**。
 *
 * 只展示前 N 对：20 只基金有 190 对，全铺出来读不动；截断数如实说明。
 */
const props = defineProps<{ block: ManagerCorrelationBlock | null }>();

const PREVIEW = 6;

const pairs = computed(() => props.block?.pairs ?? []);
const shown = computed(() => pairs.value.slice(0, PREVIEW));
const hidden = computed(() => Math.max(0, pairs.value.length - PREVIEW));
</script>

<template>
  <section class="dcorr">
    <h4 class="dcorr__title">在管基金同质度</h4>
    <p v-if="!block?.available" class="dcorr__reason">
      {{ block?.reason || "暂无可比对的在管基金" }}
    </p>
    <template v-else>
      <ul class="dcorr__list">
        <li
          v-for="pair in shown"
          :key="`${pair.a}-${pair.b}`"
          class="dcorr__row"
        >
          <span class="dcorr__pair">{{ pair.a }} / {{ pair.b }}</span>
          <span
            class="dcorr__value"
            :class="`tone-${corrTone(pair.corr) ?? 'none'}`"
            >{{ corrCellText(pair) }}</span
          >
          <span class="dcorr__tone">{{ corrToneLabel(pair.corr) }}</span>
        </li>
      </ul>
      <p v-if="hidden" class="dcorr__note">另有 {{ hidden }} 对未展示。</p>
      <p class="dcorr__note">
        相关系数高说明多只基金其实是同一只（买一只就够）；低则可能是不同策略，
        也可能是挂名——需结合任职日期看。
      </p>
    </template>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.dcorr {
  margin-top: var(--space-5);
}

.dcorr__title {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-primary);
}

.dcorr__reason,
.dcorr__note {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dcorr__note {
  margin-top: var(--space-2);
}

.dcorr__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: 0;
  margin: 0;
  list-style: none;
}

.dcorr__row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 96px 72px;
  gap: var(--space-2);
  font-size: var(--text-small);
}

.dcorr__pair {
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text-secondary);
  white-space: nowrap;
}

.dcorr__value {
  font-variant-numeric: tabular-nums;
  text-align: right;
}

/* 墨色递进表达强度，不涂红绿——见组件注释 */
.dcorr__value.tone-high {
  color: var(--text-primary);
}

.dcorr__value.tone-mid {
  color: var(--text-secondary);
}

.dcorr__value.tone-low {
  color: var(--text-tertiary-ink);
}

.dcorr__tone {
  color: var(--text-tertiary-ink);
}
</style>
