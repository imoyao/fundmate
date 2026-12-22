<script setup lang="ts">
import { ref } from "vue";
import type { ManagerScoreDimension } from "@/api/products";
import {
  bulletBand,
  bulletBarPercent,
  percentText,
  rankText
} from "./mgrModel";

/**
 * 经理评分六项能力的子弹图明细（2026-12-22；同日二次修订时从
 * `ManagerScoreRadar.vue` 拆出——那个文件加了并排布局后顶到 400 行硬上限）。
 *
 * 每行 = 背景三档带（弱 / 中 / 优）+ 中心条（该维度同类百分位）+ 50% 中位竖线
 * + 右侧精确名次「1532 / 3161」。与雷达**同序同源**（同一份 dimensions）：
 * 雷达给轮廓，这里给「落在同类哪一档 + 精确名次」，互补不重复。
 *
 * hover 只做行高亮（视觉焦点），不联动图表——高层 `percent` 已在每行条上。
 */
defineProps<{ dimensions: ManagerScoreDimension[] }>();

const activeKey = ref<string | null>(null);
</script>

<template>
  <div class="mgr-score-bullets">
    <ul class="mgr-score-bullets__list">
      <li
        v-for="d in dimensions"
        :key="d.key"
        class="mgr-score-bullets__row"
        :class="{ 'is-active': activeKey === d.key }"
        @mouseenter="activeKey = d.key"
        @mouseleave="activeKey = null"
      >
        <span class="mgr-score-bullets__label">{{ d.label }}</span>
        <span
          class="mgr-score-bullets__track"
          :aria-label="`${d.label} 同类百分位 ${percentText(d.percent, 1)}`"
        >
          <span class="mgr-score-bullets__band mgr-score-bullets__band--weak" />
          <span class="mgr-score-bullets__band mgr-score-bullets__band--mid" />
          <span
            class="mgr-score-bullets__band mgr-score-bullets__band--strong"
          />
          <span
            class="mgr-score-bullets__bar"
            :class="`is-${bulletBand(d.percent)}`"
            :style="{ width: bulletBarPercent(d.percent) + '%' }"
          />
          <span class="mgr-score-bullets__median" />
        </span>
        <span class="mgr-score-bullets__rank">{{
          rankText(d.rank, d.peer_count) ?? "—"
        }}</span>
      </li>
    </ul>
    <p class="mgr-score-bullets__legend">
      弱 &lt;50% · 中 50~80% · 优 ≥80% · 竖线 = 同类中位 50%
    </p>
  </div>
</template>

<style lang="scss" scoped>
.mgr-score-bullets {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;

  &__list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 0;
    margin: 0;
    list-style: none;
  }

  &__row {
    display: grid;
    grid-template-columns: 88px minmax(0, 1fr) 76px;
    gap: var(--space-2);
    align-items: center;
    padding: 4px 2px;
    font-size: var(--text-label);
    border-radius: var(--radius-sm);

    &.is-active {
      background: var(--bg-muted);
    }
  }

  &__label {
    color: var(--text-secondary);
    white-space: nowrap;
  }

  &__track {
    position: relative;
    display: flex;
    height: 12px;
    overflow: hidden;
    background: var(--bg-muted);
    border-radius: var(--radius-pill);
  }

  &__band {
    height: 100%;

    &--weak {
      width: 50%;
      background: var(--bg-muted);
    }

    &--mid {
      width: 30%;
      background: var(--brand-100);
    }

    &--strong {
      width: 20%;
      background: var(--brand-200, var(--brand-100));
    }
  }

  &__bar {
    position: absolute;
    top: 2px;
    left: 0;
    height: 8px;
    background: var(--chart-01, var(--brand-500));
    border-radius: var(--radius-pill);

    &.is-weak {
      background: var(--color-warning-ink);
    }
  }

  &__median {
    position: absolute;
    top: 0;
    left: 50%;
    width: 2px;
    height: 100%;
    background: var(--text-primary);
  }

  &__rank {
    font-variant-numeric: tabular-nums;
    color: var(--text-tertiary-ink);
    text-align: right;
    white-space: nowrap;
  }

  &__legend {
    margin: 0;
    font-size: var(--text-label);
    line-height: 1.5;
    color: var(--text-tertiary-ink);
  }
}
</style>
