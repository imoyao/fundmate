<script setup lang="ts">
import { nextTick, ref, watch } from "vue";
import echarts from "@/plugins/echarts";
import { useEchartsLifecycle } from "@/composables/echarts/useEchartsLifecycle";
import { getCssVar, getCssVarWithAlpha } from "@/composables/echarts/theme";
import type { HtbrScorePayload } from "@/api/products";
import { percentText, rankText } from "./mgrModel";

/**
 * 华泰经理评分：7 轴雷达图 + 维度明细（2026-12-22）。
 *
 * 7 条记录（含「综合评价」）全部画进雷达图：综合评价是上游返回的独立记录（同类池
 * 3513），不是前端加权出来的总分，不抽出来当「总分卡片」。维度名用完整中文，
 * 各维度同类池大小不同，脚注说明不可跨维比较绝对差距。
 */
const props = defineProps<{ payload: HtbrScorePayload }>();

const chartRef = ref<HTMLElement | null>(null);

function buildRadarOption(payload: HtbrScorePayload) {
  const dims = payload.dimensions ?? [];
  const textColor = getCssVar("--text-secondary", "#6b655c");
  const lineColor = getCssVar("--border-light", "#f0ebe4");
  const brand = getCssVar("--chart-01", "#E8552D");
  return {
    tooltip: { trigger: "item" },
    radar: {
      indicator: dims.map(d => ({ name: d.label, max: 100 })),
      radius: "64%",
      splitNumber: 4,
      axisName: { color: textColor, fontSize: 11 },
      axisLine: { lineStyle: { color: lineColor } },
      splitLine: { lineStyle: { color: lineColor } },
      splitArea: { show: false }
    },
    series: [
      {
        type: "radar",
        data: [
          {
            value: dims.map(d => d.percent),
            name: "同类百分位",
            symbolSize: 4,
            lineStyle: { color: brand, width: 2 },
            itemStyle: { color: brand },
            areaStyle: {
              color: getCssVarWithAlpha("--chart-01", 0.18, "#E8552D")
            }
          }
        ]
      }
    ]
  };
}

const { render } = useEchartsLifecycle(
  [
    {
      ref: chartRef,
      build: el => {
        const chart = echarts.init(el);
        chart.setOption(buildRadarOption(props.payload));
        return chart;
      }
    }
  ],
  { autoRenderOnMount: false }
);

watch(
  () => props.payload,
  async () => {
    await nextTick();
    render();
  }
);
</script>

<template>
  <div class="mgr-score-radar">
    <div class="mgr-score-radar__wrap">
      <div
        ref="chartRef"
        class="mgr-score-radar__chart"
        role="img"
        aria-label="基金经理能力雷达图"
      />
      <ul class="mgr-score-radar__dims">
        <li
          v-for="d in payload.dimensions"
          :key="d.key"
          class="mgr-score-radar__dim"
        >
          <span class="mgr-score-radar__dim-label">{{ d.label }}</span>
          <span class="mgr-score-radar__dim-value">{{
            percentText(d.percent)
          }}</span>
          <span
            v-if="rankText(d.rank, d.peer_count)"
            class="mgr-score-radar__dim-rank"
          >
            {{ rankText(d.rank, d.peer_count) }}
          </span>
        </li>
      </ul>
    </div>
    <p class="mgr-score-radar__foot">
      各维度为同类基金池中的百分位（越高越靠前）；不同维度的同类池大小不同，不可直接比较绝对差距。
      <template v-if="payload.as_of"
        >数据截止 {{ payload.as_of }} · </template
      >来源：{{ payload.channel }}（{{ payload.vendor }}）{{
        payload.type_name ? ` · ${payload.type_name}` : ""
      }}
    </p>
  </div>
</template>

<style lang="scss" scoped>
.mgr-score-radar {
  &__wrap {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-4);
    align-items: center;
  }

  &__chart {
    flex: 1 1 260px;
    min-width: 240px;
    height: 260px;
  }

  &__dims {
    display: flex;
    flex: 1 1 220px;
    flex-direction: column;
    gap: var(--space-1);
    padding: 0;
    margin: 0;
    list-style: none;
  }

  &__dim {
    display: grid;
    grid-template-columns: 1fr auto auto;
    gap: var(--space-2);
    align-items: baseline;
    padding: 4px 0;
    font-size: var(--text-label);
    border-bottom: 1px solid var(--border-light);
  }

  &__dim-label {
    color: var(--text-secondary);
  }

  &__dim-value {
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);
  }

  &__dim-rank {
    min-width: 84px;
    font-variant-numeric: tabular-nums;
    color: var(--text-tertiary-ink);
    text-align: right;
  }

  &__foot {
    margin: var(--space-3) 0 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-tertiary-ink);
  }
}
</style>
