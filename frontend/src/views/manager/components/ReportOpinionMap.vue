<!--
  观点地图气泡图（#4167，design.md §5.4）：横轴月均超额、纵轴胜率、
  气泡大小 = 样本月数；与同页四象限格共用键实现双向高亮。
  纵轴按实际数据范围自适应，不留半屏空白；坐标来自事实层象限统计。
-->
<template>
  <div class="romap">
    <VChart
      v-if="points.length"
      :option="option"
      :init-options="initOptions"
      autoresize
      @mouseover="onHover"
      @mouseout="emit('select', '')"
    />
    <p v-else class="romap__empty">象限样本不足，暂不绘制观点地图</p>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import VChart from "vue-echarts";
import { getCssVar, useThemeTick } from "@/composables/echarts/theme";

defineOptions({ name: "ReportOpinionMap" });

interface QuadrantCell {
  key: string;
  label: string;
  mean_excess: number | null;
  win_rate: number | null;
  months: number | null;
}

const props = withDefaults(
  defineProps<{ cells: QuadrantCell[]; selectedKey?: string }>(),
  { selectedKey: "" }
);
const emit = defineEmits<{ (e: "select", key: string): void }>();

const themeTick = useThemeTick();
const initOptions = { renderer: "svg" as const };

function token(name: string, fallback: string): string {
  void themeTick.value;
  return getCssVar(name, fallback);
}

const points = computed(() =>
  props.cells.filter(
    c => c.mean_excess != null && c.win_rate != null && c.months != null
  )
);

/** 纵轴按实际胜率范围自适应，避免气泡挤在顶部/中部、下半区纯空 */
const yRange = computed(() => {
  const wins = points.value.map(c => c.win_rate as number);
  if (!wins.length) return { min: 0, max: 100 };
  let min = Math.max(0, Math.floor((Math.min(...wins) - 10) / 10) * 10);
  let max = Math.min(100, Math.ceil((Math.max(...wins) + 10) / 10) * 10);
  if (max - min < 20) {
    min = Math.max(0, min - 10);
    max = Math.min(100, max + 10);
  }
  return { min, max };
});

function onHover(params: unknown) {
  const data = (params as { data?: unknown })?.data;
  const key =
    data && typeof data === "object" && "key" in data
      ? String((data as { key?: unknown }).key || "")
      : "";
  emit("select", key);
}

const option = computed(() => {
  const ink = token("--text-primary", "#2a2521");
  const muted = token("--text-tertiary-ink", "#8c8478");
  const line = token("--border-light", "#ece5db");
  const rise = token("--color-rise", "#e34f38");
  const fall = token("--color-fall-ink", "#1f6b43");
  return {
    animation: false,
    grid: { left: 48, right: 24, top: 16, bottom: 44 },
    tooltip: {
      trigger: "item",
      confine: true,
      backgroundColor: token("--bg-card", "#fffdf9"),
      borderColor: line,
      textStyle: { color: ink, fontSize: 12 },
      formatter: (p: {
        data?: { label?: string; mean?: number; win?: number; months?: number };
      }) => {
        const d = p.data;
        if (!d) return "";
        return `${d.label}<br/>月均超额 ${d.mean}% · 胜率 ${d.win}% · ${d.months} 个月`;
      }
    },
    xAxis: {
      type: "value",
      name: "月均超额 %",
      nameLocation: "middle",
      nameGap: 26,
      nameTextStyle: { color: muted, fontSize: 11 },
      axisLine: { lineStyle: { color: line } },
      axisTick: { show: false },
      axisLabel: { color: muted, fontSize: 11 }
    },
    yAxis: {
      type: "value",
      name: "胜率 %",
      nameLocation: "middle",
      nameGap: 34,
      min: yRange.value.min,
      max: yRange.value.max,
      nameTextStyle: { color: muted, fontSize: 11 },
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { lineStyle: { color: line, type: "dashed" } },
      axisLabel: { color: muted, fontSize: 11 }
    },
    series: [
      {
        type: "scatter",
        data: points.value.map(c => ({
          key: c.key,
          label: c.label,
          mean: c.mean_excess,
          win: Math.round(c.win_rate || 0),
          months: c.months,
          value: [c.mean_excess, Math.round(c.win_rate || 0)],
          symbolSize: Math.max(14, Math.sqrt(c.months || 1) * 8),
          itemStyle: {
            color: (c.mean_excess || 0) >= 0 ? rise : fall,
            opacity: props.selectedKey
              ? props.selectedKey === c.key
                ? 0.95
                : 0.3
              : 0.75,
            borderColor: props.selectedKey === c.key ? ink : "transparent",
            borderWidth: props.selectedKey === c.key ? 2 : 0
          }
        })),
        label: {
          show: true,
          position: "right",
          formatter: "{b}",
          color: ink,
          fontSize: 11
        },
        markLine: {
          silent: true,
          symbol: "none",
          lineStyle: { color: muted, type: "dashed", width: 0.8 },
          label: { show: false },
          data: [{ xAxis: 0 }, { yAxis: 50 }]
        }
      }
    ]
  };
});
</script>

<style lang="scss" scoped>
.romap {
  width: 100%;
  height: 220px;
}

.romap__empty {
  padding: var(--space-6) 0;
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
  text-align: center;
}
</style>
