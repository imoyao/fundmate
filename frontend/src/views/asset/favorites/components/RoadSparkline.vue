<!--
  RoadSparkline · 未竟之蹊卡片封面（走势缩略图）

  小红书式「封面大图」在这里不是照片，而是标的自己的价格曲线：
  用类型色渲染区域渐变 + 折线，涨红跌绿（--color-rise / --color-fall）。
  无历史数据时降级为类型色纹理，不画假曲线（AGENTS.md：禁止编造数值）。

  封面按「真实有没有曲线」分两类：
  - 股票 / 基金 / 指数 / 可转债：按封面实际宽高比重算 SVG viewBox，
    preserveAspectRatio="none" + vector-effect="non-scaling-stroke" 保证
    曲线纵向不失真、线宽不变形；
  - 经理 / 投顾组合：本来就没有价格曲线，不画走势、不编造净值，
    显示「无价格曲线 · 看人而非看线」，只留字标与类型色底。

  字标由 display_name 首字前端派生，空或纯符号退回类型字标，零新增字段。
-->
<template>
  <div
    class="road-cover"
    :class="{ 'is-empty': !points, 'is-no-trend': Boolean(noTrendText) }"
    :style="{ '--cover-color': color, '--cover-ratio': ratio }"
  >
    <div class="road-cover__tint" />
    <svg
      v-if="points"
      class="road-cover__chart"
      :viewBox="`0 0 ${WIDTH} ${svgHeight}`"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <defs>
        <linearGradient :id="gradientId" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" :stop-color="strokeColor" stop-opacity="0.3" />
          <stop offset="100%" :stop-color="strokeColor" stop-opacity="0" />
        </linearGradient>
      </defs>
      <polygon :points="areaPoints" :fill="`url(#${gradientId})`" />
      <polyline
        :points="points"
        fill="none"
        :stroke="strokeColor"
        stroke-width="2"
        stroke-linejoin="round"
        stroke-linecap="round"
        vector-effect="non-scaling-stroke"
      />
    </svg>
    <!-- 无走势数据的封底面：类型色斜纹渐隐纹理 + 折线水印（装饰线稿，非数据） -->
    <div
      v-else-if="!noTrendText"
      class="road-cover__pattern"
      aria-hidden="true"
    >
      <svg
        class="road-cover__placeholder"
        viewBox="0 0 120 24"
        preserveAspectRatio="none"
        fill="none"
        aria-hidden="true"
      >
        <polyline
          points="2,17 18,12 34,15 52,6 70,12 88,7 118,10"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
          vector-effect="non-scaling-stroke"
        />
        <circle cx="2" cy="17" r="1.6" fill="currentColor" />
        <circle cx="118" cy="10" r="1.6" fill="currentColor" />
      </svg>
    </div>
    <span v-if="coverMark" class="road-cover__mark" aria-hidden="true">{{
      coverMark
    }}</span>
    <span v-if="noTrendText" class="road-cover__caption">{{
      noTrendText
    }}</span>
    <span v-else-if="reason" class="road-cover__reason">{{ reason }}</span>
    <div v-if="metricLabel" class="road-cover__metric">{{ metricLabel }}</div>
    <slot />
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { trendChangePct } from "../helpers";

const props = withDefaults(
  defineProps<{
    /** 收盘价序列；长度 < 2 时降级为占位纹理 */
    series: number[];
    /** 类型主色（封面色层与曲线的基色） */
    color?: string;
    /** 封面标注（净值/价格/点位），空字符串不渲染 */
    metricLabel?: string;
    /** 封面宽高比，如 "4/3"、"4/5"；viewBox 随它重算，避免横图硬拉竖版 */
    ratio?: string;
    /** 名称首字派生的字标；空串不渲染 */
    coverMark?: string;
    /** 关注理由（add_reason），空串不渲染 */
    reason?: string;
    /** 无价格曲线时的说明（经理 / 投顾组合）；非空则不画占位纹理 */
    noTrendText?: string;
  }>(),
  {
    color: "var(--asset-cat-stock)",
    metricLabel: "",
    ratio: "4/3",
    coverMark: "",
    reason: "",
    noTrendText: ""
  }
);

const WIDTH = 280;
const PADDING = 10;

/** 按封面宽高比重算 viewBox 高度，曲线比例与容器一致 */
const svgHeight = computed(() => {
  const [rw, rh] = (props.ratio || "4/3").split("/").map(Number);
  return rw > 0 && rh > 0 ? Math.round((WIDTH * rh) / rw) : 210;
});

// 同一页面多张卡片时保证渐变 id 唯一
let seed = 0;
const gradientId = `road-cover-gradient-${(seed += 1)}-${Math.random()
  .toString(36)
  .slice(2, 8)}`;

const coordinates = computed<string[]>(() => {
  const series = props.series ?? [];
  if (series.length < 2) return [];
  const min = Math.min(...series);
  const max = Math.max(...series);
  const range = max - min || 1;
  const step = (WIDTH - PADDING * 2) / (series.length - 1);
  return series.map((value, index) => {
    const x = PADDING + step * index;
    const y =
      PADDING + (svgHeight.value - PADDING * 2) * (1 - (value - min) / range);
    return `${x.toFixed(2)},${y.toFixed(2)}`;
  });
});

const points = computed(() =>
  coordinates.value.length ? coordinates.value.join(" ") : ""
);

const areaPoints = computed(() => {
  if (!coordinates.value.length) return "";
  const last = coordinates.value[coordinates.value.length - 1].split(",")[0];
  const first = coordinates.value[0].split(",")[0];
  return `${first},${svgHeight.value} ${points.value} ${last},${svgHeight.value}`;
});

/** 曲线颜色按区间涨跌走涨跌语义令牌（类型色只做封面底色） */
const strokeColor = computed(() => {
  const pct = trendChangePct(props.series ?? []);
  if (pct == null || pct === 0) return "var(--text-tertiary)";
  return pct > 0 ? "var(--color-rise)" : "var(--color-fall)";
});
</script>

<style scoped>
.road-cover {
  position: relative;
  min-height: 150px;
  aspect-ratio: var(--cover-ratio, 4/3);
  overflow: hidden;
  background: var(--bg-soft);
  transition:
    box-shadow 0.2s ease,
    transform 0.2s ease;
}

.road-cover.is-no-trend {
  min-height: 180px;
}

/* 类型色层：用 opacity 而非 color-mix，兼容性更稳且令牌可换肤 */
.road-cover__tint {
  position: absolute;
  inset: 0;
  background: var(--cover-color);
  opacity: 0.16;
}

.road-cover.is-empty:not(.is-no-trend) .road-cover__tint {
  display: none;
}

.road-cover__chart {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}

/* 无数据封底面：类型色斜纹渐隐纹理 */
.road-cover__pattern {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background:
    linear-gradient(
      180deg,
      color-mix(in srgb, var(--cover-color) 8%, transparent),
      color-mix(in srgb, var(--cover-color) 20%, transparent)
    ),
    repeating-linear-gradient(
      -45deg,
      color-mix(in srgb, var(--cover-color) 14%, transparent) 0 2px,
      transparent 2px 10px
    );
}

.road-cover__placeholder {
  width: calc(100% - 48px);
  height: 24px;
  color: color-mix(in srgb, var(--cover-color) 70%, var(--text-inverse));
  opacity: 0.9;
}

:root.dark .road-cover__placeholder {
  color: color-mix(in srgb, var(--cover-color) 55%, var(--text-primary));
}

/* 大号字标：与走势同层，名称首字派生，不新起字段 */
.road-cover__mark {
  position: absolute;
  right: 12px;
  bottom: 28px;
  font-family: var(--font-serif, serif);
  font-size: var(--text-display-lg);
  font-weight: 600;
  line-height: 1;
  color: rgb(255 255 255 / 42%);
  letter-spacing: -0.06em;
  pointer-events: none;
  user-select: none;
}

/* 关注理由（没有走势图时位于中部；有走势图时位于底部上方） */
.road-cover__reason,
.road-cover__caption {
  position: absolute;
  bottom: 38px;
  left: 10px;
  z-index: 1;
  max-width: calc(100% - 20px);
  padding: 2px 9px;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  color: var(--text-secondary);
  white-space: nowrap;
  background: var(--glass-bg);
  border-radius: var(--radius-pill);
}

.road-cover__caption {
  bottom: 50%;
  transform: translateY(50%);
}

/* 封面标注（净值 / 价格 / 点位），与类型胶囊区分层级 */
.road-cover__metric {
  position: absolute;
  bottom: 10px;
  left: 10px;
  padding: 1px 7px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  background: var(--glass-bg);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}
</style>
