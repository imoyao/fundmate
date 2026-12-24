<!-- frontend/src/views/explore/components/nationalTeam/NtShareTrend.vue -->
<!-- 汪汪队核心组合计份额走势（core 组合计份额，亿份） -->
<script setup lang="ts">
import { computed, ref } from "vue";
import VChart from "vue-echarts";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import {
  getCssVar,
  getCssVarWithAlpha,
  useThemeTick
} from "@/composables/echarts/theme";

const props = defineProps<{
  trend: { dates: string[]; values: (number | null)[] };
}>();

const themeTick = useThemeTick();

const RANGE_OPTIONS = [
  { label: "近3月", value: 90 },
  { label: "近半年", value: 180 },
  { label: "近1年", value: 250 },
  { label: "全部", value: 9999 }
] as const;
const range = ref<number>(180);

const hasData = computed(() => props.trend.dates.length > 1);
const sliced = computed(() => {
  const d = props.trend.dates;
  const v = props.trend.values;
  if (!d.length)
    return { dates: [] as string[], values: [] as (number | null)[] };
  const start = Math.max(0, d.length - range.value);
  return { dates: d.slice(start), values: v.slice(start) };
});

const chartOption = computed(() => {
  void themeTick.value; // 暗色切换时重算
  const { dates, values } = sliced.value;
  const brand = getCssVar("--brand-700", "#e34f38");
  return {
    tooltip: {
      trigger: "axis",
      valueFormatter: (val: number) => `${val} 亿份`
    },
    grid: { left: 56, right: 20, top: 16, bottom: 32 },
    xAxis: {
      type: "category",
      data: dates,
      boundaryGap: false,
      axisLabel: { fontSize: 11, hideOverlap: true },
      axisLine: {
        lineStyle: { color: getCssVar("--border-default", "#e5ddd4") }
      }
    },
    yAxis: {
      type: "value",
      scale: true,
      axisLabel: { fontSize: 11, formatter: "{value}" },
      splitLine: {
        lineStyle: {
          color: getCssVar("--border-light", "#f0ebe4"),
          type: "dashed"
        }
      }
    },
    series: [
      {
        name: "合计份额",
        type: "line",
        data: values,
        smooth: true,
        showSymbol: false,
        lineStyle: { color: brand, width: 2 },
        areaStyle: {
          color: {
            type: "linear",
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              {
                offset: 0,
                color: getCssVarWithAlpha("--color-rise", 0.22, "#e34f38")
              },
              {
                offset: 1,
                color: getCssVarWithAlpha("--color-rise", 0.02, "#e34f38")
              }
            ]
          }
        }
      }
    ]
  };
});
</script>

<template>
  <CardBlock class="nt-trend">
    <SectionHeader title="汪汪队核心组合计份额">
      <template #action>
        <SegmentedControl
          v-model="range"
          :options="RANGE_OPTIONS"
          size="small"
          aria-label="份额趋势区间"
        />
      </template>
    </SectionHeader>
    <div v-if="hasData" class="nt-trend__chart">
      <v-chart :option="chartOption" :autoresize="true" style="height: 280px" />
    </div>
    <div v-else class="nt-trend__empty">暂无份额历史序列</div>
  </CardBlock>
</template>

<style lang="scss" scoped>
.nt-trend__chart {
  width: 100%;
  margin-top: 8px;
}

.nt-trend__empty {
  padding: 32px;
  font-size: var(--text-small);
  color: var(--text-tertiary);
  text-align: center;
}
</style>
