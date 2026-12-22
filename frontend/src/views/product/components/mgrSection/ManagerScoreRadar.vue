<script setup lang="ts">
import { nextTick, ref, watch } from "vue";
import echarts from "@/plugins/echarts";
import { useEchartsLifecycle } from "@/composables/echarts/useEchartsLifecycle";
import { getCssVar, getCssVarWithAlpha } from "@/composables/echarts/theme";
import type { HtbrScorePayload, ManagerScoreDimension } from "@/api/products";
import { percentText, rankBarPercent, rankCellText } from "./mgrModel";

/**
 * 华泰经理评分：7 轴雷达图 + 右侧名次条（2026-12-22）。
 *
 * 7 条记录（含「综合评价」）全部画进雷达图：综合评价是上游返回的独立记录（同类池
 * 3513），不是前端加权出来的总分，不抽出来当「总分卡片」。
 *
 * ## 为什么右侧是名次条、不是百分位表
 *
 * `percent = (1 - rank / peer) × 100`——百分位与名次是同一份数据的两种表达，
 * 右侧再列一遍百分位就是冗余。故右侧改为**名次条**：条长仍用百分位（视觉上排序），
 * 但文字标的是雷达图没有的「第 N 名 · 共 M 人」——池大小逐维不同（3513/1654/…），
 * 具体名次比归一化百分比更有冲击力，也避免「148/1654 比 35/3513 差」的误读。
 * 雷达图顶点直接标百分位数字，两处分工：左看轮廓、右看精确名次。
 */
const props = defineProps<{ payload: HtbrScorePayload }>();

const chartRef = ref<HTMLElement | null>(null);

/** 右侧名次条：按百分位降序，最强的排最上（不改 payload 顺序，纯派生） */
const rankedDims = (): ManagerScoreDimension[] =>
  [...(props.payload.dimensions ?? [])].sort((a, b) => b.percent - a.percent);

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
            // 顶点直接标百分位数字（雷达图通病：只有形状读不出具体值）。
            // ECharts 按 dimIndex 逐顶点调 formatter，params.value 是该顶点的标量值；
            // 少数版本给整条数组，故做兼容判断，避免把数字当下标取到 undefined。
            label: {
              show: true,
              formatter: (p: { value: number | number[] }) => {
                const v = Array.isArray(p.value) ? p.value[0] : p.value;
                return typeof v === "number" && Number.isFinite(v)
                  ? v.toFixed(1)
                  : "";
              },
              color: textColor,
              fontSize: 11,
              position: "top"
            },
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

const { render } = useEchartsLifecycle([
  {
    ref: chartRef,
    build: el => {
      const chart = echarts.init(el);
      chart.setOption(buildRadarOption(props.payload));
      return chart;
    }
  }
]);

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
        <li v-for="d in rankedDims()" :key="d.key" class="mgr-score-radar__dim">
          <div class="mgr-score-radar__dim-head">
            <span class="mgr-score-radar__dim-label">{{ d.label }}</span>
            <span
              v-if="rankCellText(d.rank, d.peer_count)"
              class="mgr-score-radar__dim-rank"
            >
              {{ rankCellText(d.rank, d.peer_count) }}
            </span>
          </div>
          <div class="mgr-score-radar__dim-track">
            <div
              class="mgr-score-radar__dim-fill"
              :style="{ width: rankBarPercent(d.percent) + '%' }"
            />
          </div>
        </li>
      </ul>
    </div>
    <p class="mgr-score-radar__foot">
      <template v-if="payload.as_of">数据截止 {{ payload.as_of }} · </template
      >来源：{{ payload.channel }}（{{ payload.vendor }}）{{
        payload.type_name ? ` · ${payload.type_name}` : ""
      }}
    </p>
  </div>
</template>

<style lang="scss" scoped>
.mgr-score-radar {
  // 上下堆叠而非左右并排：外层两栏各约 548px，若雷达图与名次条再并排，
  // 「第148名·共1654人」+维度名会被压进 220px 而换行。改为雷达图占满宽度
  // 画大、名次条在下方横向铺满，每条都有充足宽度，窄屏也无需额外处理。
  &__wrap {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  &__chart {
    width: 100%;
    height: 280px;
  }

  &__dims {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    padding: 0;
    margin: 0;
    list-style: none;
  }

  &__dim {
    padding: 4px 0;
    font-size: var(--text-label);
  }

  &__dim-head {
    display: flex;
    gap: var(--space-2);
    align-items: baseline;
    justify-content: space-between;
    margin-bottom: 4px;
  }

  &__dim-label {
    color: var(--text-secondary);
  }

  &__dim-rank {
    font-variant-numeric: tabular-nums;
    color: var(--text-tertiary-ink);
    text-align: right;
  }

  &__dim-track {
    height: 6px;
    overflow: hidden;
    background: var(--bg-muted);
    border-radius: var(--radius-pill);
  }

  &__dim-fill {
    height: 100%;
    background: var(--chart-01, var(--brand-500));
    border-radius: var(--radius-pill);
  }

  &__foot {
    margin: var(--space-3) 0 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-tertiary-ink);
  }
}
</style>
