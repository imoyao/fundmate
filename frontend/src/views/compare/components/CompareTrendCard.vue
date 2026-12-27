<!--
  归一化走势卡（#1969 / design §10.2）：服务端已把点位归一到 100，前端只画图。
  一图只回答一个问题：同区间起点下谁相对更强。

  §10.2 起增加 focus / hover 高亮：悬停或点击图例项、悬停曲线时对应曲线加粗，
  其余曲线降透明度；键盘 Tab 到图例项后 Enter / Space 可固定高亮（再按取消）。
  经理品类的走势以代表作基金净值代理，口径写进 SectionHeader info 与后端 caveats。
-->
<template>
  <CardBlock
    v-if="geometry || result.trend?.reason"
    class="compare-page__section"
  >
    <SectionHeader title="走势对比" :info="trendInfo" />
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
          class="compare-chart__line"
          :class="{ 'is-active': isActive(line.key) }"
          :d="line.d"
          fill="none"
          :stroke="line.colorVar"
          :stroke-width="isActive(line.key) ? 3.5 : 2"
          :opacity="highlighted === null || isActive(line.key) ? 1 : 0.22"
          stroke-linecap="round"
          stroke-linejoin="round"
          vector-effect="non-scaling-stroke"
          @mouseenter="onHover(line.key)"
          @mouseleave="onLeave"
          @click="onTogglePin(line.key)"
        />
      </svg>
      <div class="compare-legend">
        <button
          v-for="(col, i) in result.columns"
          :key="col.key"
          type="button"
          class="compare-legend__item"
          :class="{ 'is-active': isActive(col.key) }"
          :aria-pressed="isActive(col.key)"
          :title="`高亮 ${col.name}`"
          @mouseenter="onHover(col.key)"
          @mouseleave="onLeave"
          @click="onTogglePin(col.key)"
        >
          <i
            class="compare-legend__dot"
            :style="{ backgroundColor: `var(${dotToken(i)})` }"
          />
          {{ col.name }}
        </button>
      </div>
    </template>
  </CardBlock>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { CompareResult } from "@/api/products/compare";
import { COMPARE_DOT_TOKENS } from "@/composables/compareBasket";
import { baselineY, buildTrendGeometry } from "../compareModel";

defineOptions({ name: "CompareTrendCard" });

const props = defineProps<{
  result: CompareResult;
}>();

const hoverKey = ref<string | null>(null);
/** 点击 / 键盘固定高亮：hover 离开后仍保留，再点一次取消 */
const pinnedKey = ref<string | null>(null);

/** 当前高亮：固定优先于悬停；null 表示不高亮任何一条（全部正常显示） */
const highlighted = computed(() => pinnedKey.value ?? hoverKey.value);

const geometry = computed(() =>
  buildTrendGeometry(props.result, COMPARE_DOT_TOKENS)
);
const baseline = computed(() =>
  geometry.value ? baselineY(geometry.value) : null
);

const isManagerProxy = computed(
  () =>
    props.result.kind === "manager" ||
    props.result.trend?.proxy === "representative"
);

const trendInfo = computed(() =>
  isManagerProxy.value
    ? "区间起点归一到 100，纵轴为相对点位；基金经理走势以代表作基金净值代理，不代表经理全任期业绩。"
    : "区间起点归一到 100，纵轴为相对点位；仅比较相对涨跌，不比较绝对净值。"
);

watch(
  () => props.result,
  () => {
    hoverKey.value = null;
    pinnedKey.value = null;
  }
);

function isActive(key: string): boolean {
  return highlighted.value === key;
}

function onHover(key: string) {
  hoverKey.value = key;
}

function onLeave() {
  hoverKey.value = null;
}

function onTogglePin(key: string) {
  pinnedKey.value = pinnedKey.value === key ? null : key;
}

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
  overflow: visible;
}

.compare-chart__line {
  cursor: pointer;
  transition:
    opacity 150ms ease,
    stroke-width 150ms ease;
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
  padding: 2px var(--space-1);
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: none;
  border: none;
  border-radius: var(--radius-sm);
  transition:
    color 150ms ease,
    opacity 150ms ease;
}

.compare-legend__item:hover,
.compare-legend__item.is-active {
  font-weight: 500;
  color: var(--text-primary);
}

.compare-legend__item:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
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
