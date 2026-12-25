<!--
  归一化走势卡（#1969）：服务端已把点位归一到 100，前端只画图。
  一图只回答一个问题：同区间起点下谁相对更强。
-->
<template>
  <CardBlock
    v-if="geometry || result.trend?.reason"
    class="compare-page__section"
  >
    <SectionHeader
      title="走势对比"
      info="区间起点归一到 100，纵轴为相对点位；仅比较相对涨跌，不比较绝对净值。"
    />
    <p v-if="!geometry" class="compare-page__caveat">
      {{ result.trend?.reason }}
    </p>
    <template v-else>
      <svg
        class="compare-chart"
        :viewBox="`0 0 ${geometry.width} ${geometry.height}`"
        role="img"
        aria-label="归一化走势对比图"
        preserveAspectRatio="none"
      >
        <line
          v-if="baseline != null"
          x1="8"
          :x2="geometry.width - 8"
          :y1="baseline"
          :y2="baseline"
          stroke="var(--border-default)"
          stroke-dasharray="4 4"
        />
        <path
          v-for="line in geometry.lines"
          :key="line.key"
          :d="line.d"
          fill="none"
          :stroke="line.colorVar"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </svg>
      <div class="compare-legend">
        <span
          v-for="(col, i) in result.columns"
          :key="col.key"
          class="compare-legend__item"
        >
          <i
            class="compare-legend__dot"
            :style="{ backgroundColor: `var(${dotToken(i)})` }"
          />
          {{ col.name }}
        </span>
      </div>
    </template>
  </CardBlock>
</template>

<script setup lang="ts">
import { computed } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { CompareResult } from "@/api/products/compare";
import { COMPARE_DOT_TOKENS } from "@/composables/compareBasket";
import { baselineY, buildTrendGeometry } from "../compareModel";

defineOptions({ name: "CompareTrendCard" });

const props = defineProps<{
  result: CompareResult;
}>();

const geometry = computed(() =>
  buildTrendGeometry(props.result, COMPARE_DOT_TOKENS)
);
const baseline = computed(() =>
  geometry.value ? baselineY(geometry.value) : null
);

function dotToken(index: number) {
  return COMPARE_DOT_TOKENS[index % COMPARE_DOT_TOKENS.length];
}
</script>

<style scoped lang="scss">
.compare-page__section {
  margin-bottom: var(--space-compact);
}

.compare-chart {
  display: block;
  width: 100%;
  height: 210px;
}

.compare-legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-top: var(--space-2);
}

.compare-legend__item {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.compare-legend__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.compare-page__caveat {
  margin-top: var(--space-compact);
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}
</style>
