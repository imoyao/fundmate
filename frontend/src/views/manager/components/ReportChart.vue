<!--
  报告页图表（#4056）：只把后端算好的序列画出来，不做任何口径计算。

  为什么不用 `Charts/TimeSeriesChart`：那个组件是「多序列折线」的通用件，但报告页需要
  三类它没有的东西——回撤面积（y 轴反向、填充到 0）、按正负着色的柱、以及 1 位/2 位的
  小数格式差异。往通用件里加这三维会让它变成「什么都做一点」的组件，故单独一份，
  并在 `docs/design/components.md` 的口径下只服务报告页。

  颜色一律读 CSS 变量（design.md 禁止硬编码）：涨跌走 `--color-rise` / `--color-fall`，
  主口径走 `--brand-600`，基准走 `--text-tertiary`；暗色由 `useThemeTick` 触发重算。
-->
<template>
  <div class="rpt-chart" :style="{ height: `${height}px` }">
    <VChart
      v-if="series.length"
      ref="chartRef"
      :option="option"
      :init-options="initOptions"
      autoresize
    />
    <p v-else class="rpt-chart__empty">这条序列暂时取不到</p>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import * as echarts from "echarts";
import VChart from "vue-echarts";
import { getCssVar, useThemeTick } from "@/composables/echarts/theme";

defineOptions({ name: "ReportChart" });

import type { ReportSeries } from "./reportSeries";

const props = withDefaults(
  defineProps<{
    categories: string[];
    series: ReportSeries[];
    height?: number;
    /** tooltip / y 轴后缀，如 `%` 或空（净值指数不带单位） */
    unit?: string;
    /** y 轴小数位 */
    digits?: number;
    /** 回撤图：y 轴 0 在顶部、向下填充 */
    inverted?: boolean;
    /** 是否画 0 轴参考线（超额类图表必须画） */
    zeroLine?: boolean;
    /** 同一 group 的图表共享十字准线（#4167，design.md §9.3） */
    group?: string;
  }>(),
  {
    height: 280,
    unit: "%",
    digits: 2,
    inverted: false,
    zeroLine: false,
    group: ""
  }
);

const DEFAULT_COLORS = ["--brand-600", "--text-tertiary", "--color-fall"];
const themeTick = useThemeTick();
/** SVG renderer：交互（tooltip / 图例）与矢量清晰打印同时成立（设计稿 §9.5） */
const initOptions = { renderer: "svg" as const };
type ChartExposed = { resize: () => void; chart?: { group?: string } };
const chartRef = ref<ChartExposed | null>(null);

function connectGroup() {
  if (!props.group) return;
  const instance = chartRef.value?.chart;
  if (instance) instance.group = props.group;
  echarts.connect(props.group);
}

function token(name: string, fallback: string): string {
  void themeTick.value; // 主题切换时重算 option（#976）
  return getCssVar(name, fallback);
}

/**
 * 打印态逐图重绘（#4066 验收 3）：
 * 浏览器打印会切到纸宽布局，ResizeObserver 在 print media 下不保证触发；
 * beforeprint / afterprint 显式 resize 一次，让 SVG 按纸宽重排而不缩放糊掉。
 * 报告页没有隐藏分页（所有 section 始终在 DOM 里），故无需「展开分页」，
 * 只需保证每张图在打印布局下重新计算尺寸。
 */
function redrawForPrint() {
  if (typeof requestAnimationFrame === "undefined") return;
  requestAnimationFrame(() => chartRef.value?.resize());
}

onMounted(() => {
  void nextTick(connectGroup);
  window.addEventListener("beforeprint", redrawForPrint);
  window.addEventListener("afterprint", redrawForPrint);
});
onBeforeUnmount(() => {
  window.removeEventListener("beforeprint", redrawForPrint);
  window.removeEventListener("afterprint", redrawForPrint);
  if (props.group) echarts.disconnect(props.group);
});

const option = computed(() => {
  const ink = token("--text-primary", "#2a2521");
  const muted = token("--text-tertiary-ink", "#8c8478");
  const line = token("--border-light", "#ece5db");
  const rise = token("--color-rise", "#e34f38");
  const fall = token("--color-fall-ink", "#1f6b43");

  return {
    animation: false,
    grid: { left: 8, right: 12, top: 28, bottom: 4, containLabel: true },
    tooltip: {
      trigger: "axis",
      confine: true,
      axisPointer: { type: "cross" },
      backgroundColor: token("--bg-card", "#fffdf9"),
      borderColor: line,
      textStyle: { color: ink, fontSize: 12 },
      valueFormatter: (v: number) =>
        v == null ? "—" : `${v.toFixed(props.digits)}${props.unit}`
    },
    axisPointer: { link: [{ xAxisIndex: "all" }] },
    legend: {
      show: props.series.length > 1,
      right: 0,
      top: 0,
      icon: "roundRect",
      itemWidth: 10,
      itemHeight: 3,
      textStyle: { color: muted, fontSize: 12 }
    },
    xAxis: {
      type: "category",
      data: props.categories,
      boundaryGap: props.series.some(s => s.kind === "bar"),
      axisLine: { lineStyle: { color: line } },
      axisTick: { show: false },
      axisLabel: {
        color: muted,
        fontSize: 11,
        // 日期只显示年月，避免 700 个标签互相压住
        formatter: (v: string) => (v.length === 10 ? v.slice(2, 7) : v),
        hideOverlap: true
      }
    },
    yAxis: {
      type: "value",
      inverse: props.inverted,
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { lineStyle: { color: line, type: "dashed" } },
      axisLabel: {
        color: muted,
        fontSize: 11,
        formatter: (v: number) => `${v.toFixed(props.digits)}${props.unit}`
      }
    },
    series: props.series.map((s, i) => {
      const colorVar = s.colorVar ?? DEFAULT_COLORS[i % DEFAULT_COLORS.length];
      const base = token(colorVar, "#23456e");
      const kind = s.kind ?? "line";
      return {
        name: s.name,
        type: kind,
        data: s.data,
        smooth: false,
        symbol: "none",
        connectNulls: false,
        lineStyle: {
          width: kind === "line" ? 1.6 : undefined,
          type: s.dashed ? "dashed" : "solid",
          color: base
        },
        itemStyle: {
          color: s.colorBySign
            ? (p: { value: number }) => (p.value >= 0 ? rise : fall)
            : base
        },
        areaStyle: s.area
          ? { color: base, opacity: 0.14, origin: "start" }
          : undefined,
        barMaxWidth: 18,
        // 0 轴：超额类图表的「跑赢 / 跑输」分界，缺了它读者只能靠猜
        markLine: props.zeroLine
          ? {
              silent: true,
              symbol: "none",
              label: { show: false },
              lineStyle: { color: muted, width: 0.8 },
              data: [{ yAxis: 0 }]
            }
          : undefined
      };
    })
  };
});
</script>

<style lang="scss" scoped>
.rpt-chart {
  width: 100%;

  &__empty {
    padding: var(--space-6) 0;
    margin: 0;
    font-size: var(--text-small);
    color: var(--text-tertiary-ink);
    text-align: center;
  }
}
</style>
