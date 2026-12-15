<!-- frontend/src/views/explore/components/nationalTeam/NtCompositeChart.vue -->
<!--
  第三源 fundfof 高价值设计：托底信号综合指数全历史走势（0-100，50 中性）。
  柱越往上（红）= 集体异常申购越强；越往下（绿）= 净赎回越强。
  点击任意柱回放该交易日（与信号灯矩阵 / 异动榜联动）。
  用 VChart（vue-echarts）柱状图，BarChart 已在 plugins/echarts.ts 注册。
-->
<script setup lang="ts">
import { computed } from "vue";
import VChart from "vue-echarts";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { getCssVar, useThemeTick } from "@/composables/echarts/theme";
import type { NtFundfofDashboard } from "@/types/nationalTeam";

const props = defineProps<{
  dashboard: NtFundfofDashboard;
  activeIdx: number;
}>();
const emit = defineEmits<{ (e: "pick", idx: number): void }>();

const themeTick = useThemeTick();

const chartOption = computed(() => {
  void themeTick.value;
  const rise = getCssVar("--color-rise", "#e34f38");
  const fall = getCssVar("--color-fall", "#16a06a");
  const neutral = getCssVar("--text-tertiary", "#888780");
  const axis = getCssVar("--border-default", "#e5ddd4");
  const dev = (v: number | null) => (v == null ? null : v - 50);
  const data = props.dashboard.composite.map((v, i) => ({
    value: dev(v),
    itemStyle: {
      color:
        i === props.activeIdx
          ? getCssVar("--brand-700", "#e34f38")
          : v != null && v > 50
            ? rise
            : v != null && v < 50
              ? fall
              : neutral,
      opacity: i === props.activeIdx ? 1 : 0.75
    }
  }));
  return {
    animation: false,
    tooltip: {
      trigger: "axis",
      formatter: (params: Array<{ dataIndex: number }>) => {
        const i = params?.[0]?.dataIndex ?? 0;
        const v = props.dashboard.composite[i];
        return `${props.dashboard.dates[i]}<br/>综合指数 ${v ?? "—"}`;
      }
    },
    grid: { left: 44, right: 12, top: 10, bottom: 24 },
    xAxis: {
      type: "category",
      data: props.dashboard.dates,
      axisLabel: { fontSize: 11, hideOverlap: true },
      axisLine: { lineStyle: { color: axis } },
      axisTick: { show: false }
    },
    yAxis: {
      type: "value",
      min: -50,
      max: 50,
      axisLabel: {
        fontSize: 11,
        formatter: (v: number) => String(v + 50)
      },
      splitLine: { lineStyle: { color: axis, type: "dashed" } }
    },
    series: [
      {
        name: "综合指数偏离",
        type: "bar",
        data,
        barMaxWidth: 6,
        markLine: {
          silent: true,
          symbol: "none",
          label: { show: false },
          lineStyle: { color: axis, type: "dashed", width: 1 },
          data: [{ yAxis: 0 }]
        }
      }
    ]
  };
});

function onPick(params: { dataIndex?: number }) {
  if (typeof params?.dataIndex === "number") emit("pick", params.dataIndex);
}
</script>

<template>
  <CardBlock class="nt-composite-chart">
    <SectionHeader
      title="托底信号综合指数 · 全历史走势"
      info="0–100，50 为中性；柱越往上（红）代表集体异常申购越强，越往下（绿）代表净赎回越强。点击任意柱回放当日。"
    />
    <div class="nt-composite-chart__legend">
      <span><i class="dot is-buy" />强申购 ≥65</span>
      <span><i class="dot is-sell" />强赎回 ≤35</span>
      <span class="nt-composite-chart__note"
        >虚线＝50 中性 · 共 {{ dashboard.n_days }} 个交易日</span
      >
    </div>
    <div class="nt-composite-chart__canvas">
      <v-chart
        :option="chartOption"
        :autoresize="true"
        style="height: 200px"
        @click="onPick"
      />
    </div>
  </CardBlock>
</template>

<style lang="scss" scoped>
.nt-composite-chart__legend {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin: 8px 0;
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.nt-composite-chart__legend span {
  display: inline-flex;
  gap: 6px;
  align-items: center;
}

.dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.dot.is-buy {
  background: var(--color-rise);
}

.dot.is-sell {
  background: var(--color-fall);
}

.nt-composite-chart__note {
  margin-left: auto;
}

.nt-composite-chart__canvas {
  width: 100%;
}
</style>
