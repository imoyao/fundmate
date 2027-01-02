<!--
  OverviewMetricBand · 概览卡顶部指标带（2027-01 首屏重构）

  基金：单位净值（hero 24）+ 日涨跌 + 阶段收益（近1月 / 近3月 / 今年以来 / 近1年）；
  货基：七日年化（hero）+ 万份收益 + 阶段收益；
  股票 / ETF：最新收盘（hero）+ 日涨跌（含涨跌额）+ 区间涨跌 + 区间高低；
  指数：最新点位（hero）+ 日涨跌。

  涨跌类数字一律走 RiseFallText（涨红跌绿 + 正负号）；主数字保持中性墨色
  （与 2026-12 识别卡口径一致：颜色只留给涨跌，不把主数字涂成红绿）。
  缺失基准时保留一格「—」，不补 0、不装作没涨。
  #4313：冷基金首访净值回补在途 → 单位净值列骨架占位（8s 超时换提示语，轮询继续）。
-->
<script setup lang="ts">
import RiseFallText from "@/components/RiseFallText/index.vue";
import type { OverviewMetric } from "../productOverviewModel";

defineProps<{
  metrics: OverviewMetric[];
  /** 指标带整体为空但档案仍在回补（基金冷启动）时为 true */
  pending?: boolean;
  preparingTimedOut?: boolean;
}>();
</script>

<template>
  <dl v-if="metrics.length" class="ov-metrics" aria-label="核心指标">
    <div
      v-for="item in metrics"
      :key="item.key"
      class="metric"
      :class="{ 'metric--hero': item.hero }"
      :data-metric="item.key"
    >
      <dt class="metric__label">{{ item.label }}</dt>
      <dd v-if="item.num != null" class="metric__value">
        <RiseFallText :value="item.num" size="strong" />
      </dd>
      <dd
        v-else
        class="metric__value"
        :class="{
          'metric__value--hero': item.hero,
          'is-muted': item.muted
        }"
      >
        {{ item.value }}
      </dd>
      <dd v-if="item.note" class="metric__note">{{ item.note }}</dd>
    </div>
  </dl>

  <div v-else-if="pending" class="ov-metrics" aria-label="净值数据准备中">
    <div class="metric metric--hero">
      <dt class="metric__label">单位净值</dt>
      <template v-if="!preparingTimedOut">
        <dd class="metric__value metric__value--hero">
          <span class="metric__skeleton metric__skeleton--value" />
        </dd>
        <dd class="metric__note">
          <span class="metric__skeleton metric__skeleton--note" />
        </dd>
      </template>
      <dd v-else class="metric__note metric__note--preparing">
        净值数据准备中，稍后自动出现…
      </dd>
    </div>
  </div>
</template>

<style scoped>
@use "@/style/breakpoints" as bp;

.ov-metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(118px, 1fr));
  padding: 18px var(--space-standard);
  margin: 0;
  border-bottom: 1px solid var(--divider-default);
}

.metric {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  padding: 0 var(--space-compact);
  border-left: 1px solid var(--divider-default);
}

.metric:first-child {
  padding-left: 0;
  border-left: none;
}

.metric__label {
  font-size: var(--text-label);
  line-height: 1.4;
  color: var(--text-tertiary-ink);
  white-space: nowrap;
}

.metric__value {
  margin: 0;
  font-family: var(--font-number, monospace);
  font-size: var(--text-num-strong);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.3;
  color: var(--text-primary);
  white-space: nowrap;
}

.metric__value--hero {
  font-size: var(--text-num-hero);
  line-height: 1.2;
}

.metric__value.is-muted {
  color: var(--text-tertiary-ink);
}

.metric__note {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.4;
  color: var(--text-tertiary-ink);
  white-space: nowrap;
}

/* 「准备中」骨架（#4313）：主数字 + 日期两条呼吸条，8s 超时换提示语 */
.metric__skeleton {
  display: inline-block;
  background-color: var(--bg-soft);
  border-radius: var(--radius-pill);
  animation: metric-pending-pulse 1.2s ease-in-out infinite;
}

.metric__skeleton--value {
  width: 96px;
  height: 26px;
}

.metric__skeleton--note {
  width: 140px;
  height: 13px;
}

.metric__skeleton--value,
.metric__skeleton--note {
  display: block;
}

.metric__note--preparing {
  white-space: normal;
}

@keyframes metric-pending-pulse {
  0%,
  100% {
    opacity: 0.4;
  }

  50% {
    opacity: 1;
  }
}

@include bp.below("md") {
  .ov-metrics {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    row-gap: 14px;
  }

  .metric {
    padding: 0 10px 0 14px;
    border-left: none;
  }

  .metric:nth-child(3n + 1) {
    padding-left: 0;
  }
}

@include bp.below("sm") {
  .ov-metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    padding: 14px var(--space-compact);
  }

  .metric {
    padding: 0 8px 0 12px;
  }

  .metric:nth-child(3n + 1) {
    padding-left: 12px;
  }

  .metric:nth-child(2n + 1) {
    padding-left: 0;
  }
}
</style>
