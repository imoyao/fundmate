<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerCorrelationBlock } from "@/api/products";
import {
  corrCellText,
  corrTone,
  corrToneLabel,
  plainBasisText
} from "../deepModel";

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

const strengthWidth = (corr: number | null | undefined): number => {
  if (corr == null || !Number.isFinite(corr)) return 0;
  return Math.min(100, Math.max(0, Math.abs(corr) * 100));
};

const basisTip = computed(() => {
  const head = plainBasisText(props.block?.basis);
  const tail =
    "相关系数高说明多只基金走势接近（买一只就够）；低则可能是不同策略，也可能是挂名——需结合任职日期看。";
  return head ? `${head}。${tail}` : tail;
});
</script>

<template>
  <section class="dcorr">
    <div class="dcorr__head">
      <h4 class="dcorr__title">在管基金同质度</h4>
      <BasisTip :text="basisTip" aria-label="在管基金同质度说明" />
    </div>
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
          <span class="dcorr__track" aria-hidden="true">
            <span
              class="dcorr__bar"
              :class="`tone-${corrTone(pair.corr) ?? 'none'}`"
              :style="{ width: `${strengthWidth(pair.corr)}%` }"
            />
          </span>
          <span
            class="dcorr__value"
            :class="`tone-${corrTone(pair.corr) ?? 'none'}`"
            >{{ corrCellText(pair) }}</span
          >
          <span class="dcorr__tone">{{ corrToneLabel(pair.corr) }}</span>
        </li>
      </ul>
      <p v-if="hidden" class="dcorr__note">另有 {{ hidden }} 对未展示。</p>
    </template>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.dcorr {
  margin-top: var(--space-5);
}

.dcorr__head {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-2);
}

.dcorr__title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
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
  color: var(--text-tertiary-ink);
}

.dcorr__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}

.dcorr__row {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(60px, 1fr) 96px 72px;
  gap: var(--space-2);
  align-items: center;
  font-size: var(--text-small);
}

.dcorr__pair {
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text-secondary);
  white-space: nowrap;
}

.dcorr__track {
  height: 8px;
  background: var(--bg-subtle, var(--bg-card));
  border-radius: var(--radius-pill);
}

.dcorr__bar {
  display: block;
  height: 100%;
  border-radius: var(--radius-pill);
}

.dcorr__value {
  font-variant-numeric: tabular-nums;
  text-align: right;
}

/* 墨色递进表达强度，不涂红绿——见组件注释 */
.dcorr__bar.tone-high,
.dcorr__value.tone-high {
  color: var(--text-primary);
}

.dcorr__bar.tone-high {
  background: var(--text-primary);
}

.dcorr__bar.tone-mid {
  background: var(--text-secondary);
}

.dcorr__value.tone-mid {
  color: var(--text-secondary);
}

.dcorr__bar.tone-low {
  background: var(--text-tertiary-ink);
}

.dcorr__value.tone-low {
  color: var(--text-tertiary-ink);
}

.dcorr__tone {
  color: var(--text-tertiary-ink);
}
</style>
