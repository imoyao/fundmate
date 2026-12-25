<script setup lang="ts">
import { computed } from "vue";
import type { RadarDimension } from "./fundDiagnosisModel";

/**
 * 五维雷达图（纯 SVG，#1968）。
 *
 * 只画五个维度都有分位的情况（`radarReady`）；缺项时由宿主卡片展示提示，
 * 不用 0 分补点半张图。颜色全部走语义令牌，由 CSS 控制，不硬编码色值。
 */
const props = defineProps<{
  dimensions: RadarDimension[];
}>();

const CX = 140;
const CY = 128;
const R = 78;
const RINGS = [0.25, 0.5, 0.75, 1];

const angleAt = (index: number): number => -Math.PI / 2 + (index * 2 * Math.PI) / 5;

function polar(index: number, ratio: number): { x: number; y: number } {
  const angle = angleAt(index);
  return {
    x: CX + Math.cos(angle) * R * ratio,
    y: CY + Math.sin(angle) * R * ratio
  };
}

function pointsOf(ratios: number[]): string {
  return ratios
    .map((ratio, index) => {
      const p = polar(index, ratio);
      return `${p.x.toFixed(1)},${p.y.toFixed(1)}`;
    })
    .join(" ");
}

const rings = computed(() =>
  RINGS.map(ratio =>
    props.dimensions.map((_, index) => polar(index, ratio))
  )
);

const axes = computed(() =>
  props.dimensions.map((_, index) => {
    const end = polar(index, 1);
    return { x1: CX, y1: CY, x2: end.x, y2: end.y };
  })
);

const dataPoints = computed(() =>
  pointsOf(
    props.dimensions.map(item => Math.max(0, Math.min(100, item.score ?? 0)) / 100)
  )
);

const dots = computed(() =>
  props.dimensions.map((item, index) => {
    const ratio = Math.max(0, Math.min(100, item.score ?? 0)) / 100;
    return { ...polar(index, ratio), key: item.key };
  })
);

const labels = computed(() =>
  props.dimensions.map((item, index) => {
    const angle = angleAt(index);
    const x = CX + Math.cos(angle) * (R + 24);
    const y = CY + Math.sin(angle) * (R + 24);
    const cos = Math.cos(angle);
    const anchor =
      Math.abs(cos) < 0.3 ? "middle" : cos > 0 ? "start" : "end";
    return {
      key: item.key,
      text: item.label,
      x: x.toFixed(1),
      y: y.toFixed(1),
      anchor
    };
  })
);
</script>

<template>
  <svg
    class="fund-radar"
    viewBox="0 0 280 256"
    role="img"
    :aria-label="`五维诊断雷达图：${dimensions
      .map(item => `${item.label}${item.score ?? '—'}分`)
      .join('、')}`"
  >
    <g class="fund-radar__grid">
      <polygon
        v-for="(ring, index) in rings"
        :key="index"
        :points="
          ring.map(p => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')
        "
      />
      <line
        v-for="(axis, index) in axes"
        :key="index"
        :x1="axis.x1"
        :y1="axis.y1"
        :x2="axis.x2.toFixed(1)"
        :y2="axis.y2.toFixed(1)"
      />
    </g>
    <polygon class="fund-radar__area" :points="dataPoints" />
    <g class="fund-radar__dots">
      <circle
        v-for="dot in dots"
        :key="dot.key"
        :cx="dot.x.toFixed(1)"
        :cy="dot.y.toFixed(1)"
        r="3"
      />
    </g>
    <g class="fund-radar__labels">
      <text
        v-for="label in labels"
        :key="label.key"
        :x="label.x"
        :y="label.y"
        :text-anchor="label.anchor"
        dominant-baseline="middle"
      >
        {{ label.text }}
      </text>
    </g>
  </svg>
</template>

<style scoped>
.fund-radar {
  display: block;
  width: 100%;
  max-width: 280px;
  height: auto;
  margin: 0 auto;
}

.fund-radar__grid polygon {
  fill: none;
  stroke: var(--border-default);
  stroke-width: 1;
}

.fund-radar__grid polygon:last-of-type {
  stroke-width: 1.5;
}

.fund-radar__grid line {
  stroke: var(--border-light);
  stroke-width: 1;
}

.fund-radar__area {
  fill: var(--chart-01);
  fill-opacity: 0.16;
  stroke: var(--chart-01);
  stroke-width: 2;
  stroke-linejoin: round;
}

.fund-radar__dots circle {
  fill: var(--chart-01);
}

.fund-radar__labels text {
  font-size: 12px;
  fill: var(--text-secondary);
}
</style>
