<script setup lang="ts">
import { computed } from "vue";
import type { ManagerAnnualRow } from "@/api/products";
import { annualBarHeight, ratePercentText } from "./mgrModel";

/**
 * 基金经理分年度年化柱图（B 阶段 · 见基行事 FOF MCP 数据）。
 *
 * 设计约定（design.md「柱状图可读性」）：
 * - 柱长与年化绝对值成正比、从 0 中线起（不从最小值起，否则读错大小）；
 * - 涨红跌绿：柱体 `--color-rise/fall`、柱上文字 `-ink` 级（AA 达标）；
 * - 超过 6 年时按间隔收起年份标签（完整值进 title，可 hover 查）；
 * - 0 中线常驻，负值向下延伸。颜色全部走 CSS 变量，无硬编码色值。
 */
const props = defineProps<{
  rows: ManagerAnnualRow[];
}>();

const years = computed(() =>
  [...(props.rows ?? [])]
    .filter(
      r => r && Number.isFinite(r.year) && Number.isFinite(r.annual_yield)
    )
    .sort((a, b) => a.year - b.year)
);

const maxAbs = computed(() =>
  Math.max(0, ...years.value.map(r => Math.abs(r.annual_yield)))
);

/** 标签收起步长：≤6 全显示；>6 每 2 年一个；>12 每 3 年一个。 */
const labelStep = computed(() => {
  const n = years.value.length;
  if (n <= 6) return 1;
  if (n <= 12) return 2;
  return 3;
});

function heightOf(v: number): number {
  return annualBarHeight(v, maxAbs.value);
}

function textOf(v: number): string | undefined {
  return ratePercentText(v, 1);
}

function showLabel(index: number): boolean {
  return index % labelStep.value === 0 || index === years.value.length - 1;
}
</script>

<template>
  <div v-if="years.length" class="annual-chart">
    <div class="annual-chart__head">
      <span class="annual-chart__title">分年度年化</span>
      <span class="annual-chart__hint"
        >红涨绿跌 · 收益窗口 {{ years[0].year }}–{{
          years[years.length - 1].year
        }}</span
      >
    </div>
    <div
      class="annual-chart__plot"
      role="img"
      aria-label="经理分年度年化收益柱状图"
    >
      <!-- 0 中线：柱高从此处向上下延伸 -->
      <div class="annual-chart__zero" aria-hidden="true" />
      <div
        v-for="(r, i) in years"
        :key="r.year"
        class="annual-chart__col"
        :title="`${r.year} 年化 ${textOf(r.annual_yield) ?? '—'}`"
      >
        <!-- 上半区（正收益）：柱自中线向上 -->
        <div class="annual-chart__half annual-chart__half--up">
          <div
            v-if="r.annual_yield >= 0"
            class="annual-chart__bar"
            :style="{
              height: `${heightOf(r.annual_yield)}%`,
              background: 'var(--color-rise)'
            }"
          >
            <span
              class="annual-chart__value"
              :style="{ color: 'var(--color-rise-ink)' }"
            >
              {{ textOf(r.annual_yield) }}
            </span>
          </div>
        </div>
        <!-- 下半区（负收益）：柱自中线向下 -->
        <div class="annual-chart__half annual-chart__half--down">
          <div
            v-if="r.annual_yield < 0"
            class="annual-chart__bar annual-chart__bar--down"
            :style="{
              height: `${heightOf(r.annual_yield)}%`,
              background: 'var(--color-fall)'
            }"
          >
            <span
              class="annual-chart__value"
              :style="{ color: 'var(--color-fall-ink)' }"
            >
              {{ textOf(r.annual_yield) }}
            </span>
          </div>
        </div>
        <span
          class="annual-chart__year"
          :class="{ 'is-hidden': !showLabel(i) }"
        >
          {{ r.year }}
        </span>
      </div>
    </div>
  </div>
</template>

<style lang="scss" scoped>
.annual-chart {
  padding: var(--space-3) var(--space-4);
  margin-top: var(--space-5);
  background: var(--bg-soft);
  border-radius: var(--radius-md);

  &__head {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-3);
    align-items: baseline;
    justify-content: space-between;
    margin-bottom: var(--space-3);
  }

  &__title {
    font-size: var(--text-small);
    font-weight: 600;
    color: var(--text-primary);
  }

  &__hint {
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
  }

  &__plot {
    position: relative;
    display: flex;
    gap: var(--space-2);
    align-items: stretch;
    height: 96px;
    padding-top: var(--space-4);
  }

  &__zero {
    position: absolute;
    inset: var(--space-4) 0 20px 0;
    pointer-events: none;
    border-top: 1px solid var(--border-subtle);
  }

  &__col {
    display: flex;
    flex: 1 1 0;
    flex-direction: column;
    min-width: 0;
  }

  &__half {
    display: flex;
    flex: 1 1 0;

    &--up {
      align-items: flex-end;
    }

    &--down {
      align-items: flex-start;
    }
  }

  &__bar {
    position: relative;
    width: 100%;
    min-height: 2px;
    border-radius: 2px 2px 0 0;

    &--down {
      border-radius: 0 0 2px 2px;
    }
  }

  &__value {
    position: absolute;
    left: 50%;
    font-size: var(--text-label);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    transform: translateX(-50%);

    .annual-chart__half--up & {
      top: -14px;
    }

    .annual-chart__half--down & {
      bottom: -14px;
    }
  }

  &__year {
    height: 20px;
    font-size: var(--text-label);
    font-variant-numeric: tabular-nums;
    color: var(--text-tertiary-ink);
    text-align: center;

    &.is-hidden {
      visibility: hidden;
    }
  }
}
</style>
