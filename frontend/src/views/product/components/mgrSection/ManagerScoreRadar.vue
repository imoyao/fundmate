<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import echarts from "@/plugins/echarts";
import { useEchartsLifecycle } from "@/composables/echarts/useEchartsLifecycle";
import { getCssVar, getCssVarWithAlpha } from "@/composables/echarts/theme";
import type { HtbrScorePayload, ManagerScoreDimension } from "@/api/products";
import {
  bulletBand,
  bulletBarPercent,
  percentText,
  rankText
} from "./mgrModel";

/**
 * 华泰经理评分（2026-12-22 可视化改造）：
 * 综合评分抽成顶部 KPI + 六边形雷达（只画 6 能力）+ 子弹图明细。
 *
 * ## 为什么综合评分不进雷达
 *
 * 综合评分是上游「综合评价」独立记录（同类池 3513），是 6 能力的**汇总结论**，
 * 不是第 7 个能力方向；且它的池大小与选股/择时（1654）不同。把结论与构成并列成
 * 7 轴既混淆层级、又制造「分母不可比却被并排」的误读。故抽成顶部 KPI 条，措辞
 * 用「上游综合评价结论」——不冒充前端加权自算。
 *
 * ## 雷达 / 子弹图如何分工
 *
 * - 六边形雷达只画 6 能力，顶点标百分位，另有 50% 中位虚线环——看「能力轮廓」；
 * - 子弹图明细与雷达**同序**：背景三档带（弱/中/优）+ 中心条（百分位）+ 50% 中位线，
 *   右侧标「35 / 3513」——看「每项落在同类哪一档 + 精确名次」。
 *
 * `percent = (1 - rank/peer) × 100` 是同一份数据的两种表达，故两处不重复堆砌：
 * 雷达给归一化轮廓，子弹图给分档 + 名次，互补而非冗余。
 */
const props = defineProps<{ payload: HtbrScorePayload }>();

const chartRef = ref<HTMLElement | null>(null);
const activeKey = ref<string | null>(null);

/** 综合评分（key=overall）——抽成 KPI，不从 dimensions 里删，避免在雷达里重复 */
const overall = computed<ManagerScoreDimension | null>(
  () => (props.payload.dimensions ?? []).find(d => d.key === "overall") ?? null
);

/** 六能力：排除 overall，保持上游原始顺序（雷达与子弹图同序） */
const abilityDims = computed<ManagerScoreDimension[]>(() =>
  (props.payload.dimensions ?? []).filter(d => d.key !== "overall")
);

function buildRadarOption(payload: HtbrScorePayload) {
  const dims = (payload.dimensions ?? []).filter(d => d.key !== "overall");
  const textColor = getCssVar("--text-secondary", "#6b655c");
  const lineColor = getCssVar("--border-light", "#f0ebe4");
  const brand = getCssVar("--chart-01", "#E8552D");
  return {
    tooltip: { trigger: "item" },
    radar: {
      indicator: dims.map(d => ({ name: d.label, max: 100 })),
      radius: "62%",
      center: ["50%", "54%"],
      splitNumber: 4,
      axisName: { color: textColor, fontSize: 11 },
      axisLine: { lineStyle: { color: lineColor } },
      // 50% 中位环用虚线突出：splitNumber=4 → 4 条环，第 2 条（index 1）即 50%
      splitLine: {
        lineStyle: {
          color: [
            lineColor,
            getCssVar("--chart-01", "#E8552D"),
            lineColor,
            lineColor
          ],
          type: ["solid", "dashed", "solid", "solid"],
          width: [1, 1.5, 1, 1]
        }
      },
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
            // 顶点直接标百分位数字。ECharts 按 dimIndex 逐顶点回调 formatter，
            // params.value 多数是该顶点标量，少数版本给整条数组，故兼容判断。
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
    activeKey.value = null;
    await nextTick();
    render();
  }
);

/** 子弹图行 hover：高亮当前行（联动视觉焦点，雷达顶点数值始终可见） */
function onRowEnter(key: string) {
  activeKey.value = key;
}
function onRowLeave() {
  activeKey.value = null;
}
</script>

<template>
  <div class="mgr-score-radar">
    <!-- 综合评分 KPI：上游「综合评价」结论，不冒充自算 -->
    <div v-if="overall" class="mgr-score-radar__kpi">
      <div class="mgr-score-radar__kpi-cell">
        <span class="mgr-score-radar__kpi-label"
          >综合评分 · 上游综合评价结论</span
        >
        <span
          class="mgr-score-radar__kpi-value mgr-score-radar__kpi-value--brand"
        >
          {{ percentText(overall.percent, 1) }}
        </span>
      </div>
      <div class="mgr-score-radar__kpi-cell">
        <span class="mgr-score-radar__kpi-label">同类排名</span>
        <span class="mgr-score-radar__kpi-value">
          {{ rankText(overall.rank, overall.peer_count) ?? "—" }}
          <span v-if="overall.peer_count" class="mgr-score-radar__kpi-unit"
            >人</span
          >
        </span>
      </div>
      <div class="mgr-score-radar__kpi-cell">
        <span class="mgr-score-radar__kpi-label">超越同类</span>
        <span class="mgr-score-radar__kpi-value">
          {{ percentText(overall.percent, 2) }}
        </span>
      </div>
    </div>

    <div class="mgr-score-radar__wrap">
      <div
        ref="chartRef"
        class="mgr-score-radar__chart"
        role="img"
        aria-label="基金经理六项能力百分位雷达图"
      />
      <!-- 子弹图明细：与雷达同序；背景三档带 + 中心条 + 50% 中位线 -->
      <ul class="mgr-score-radar__bullets">
        <li
          v-for="d in abilityDims"
          :key="d.key"
          class="mgr-score-radar__bullet"
          :class="{ 'is-active': activeKey === d.key }"
          @mouseenter="onRowEnter(d.key)"
          @mouseleave="onRowLeave"
        >
          <span class="mgr-score-radar__bullet-label">{{ d.label }}</span>
          <span
            class="mgr-score-radar__bullet-track"
            :aria-label="`${d.label} 同类百分位 ${percentText(d.percent, 1)}`"
          >
            <span
              class="mgr-score-radar__bullet-band mgr-score-radar__bullet-band--weak"
            />
            <span
              class="mgr-score-radar__bullet-band mgr-score-radar__bullet-band--mid"
            />
            <span
              class="mgr-score-radar__bullet-band mgr-score-radar__bullet-band--strong"
            />
            <span
              class="mgr-score-radar__bullet-bar"
              :class="`is-${bulletBand(d.percent)}`"
              :style="{ width: bulletBarPercent(d.percent) + '%' }"
            />
            <span class="mgr-score-radar__bullet-median" />
          </span>
          <span class="mgr-score-radar__bullet-rank">{{
            rankText(d.rank, d.peer_count) ?? "—"
          }}</span>
        </li>
      </ul>
      <p class="mgr-score-radar__legend">
        弱 &lt;50% · 中 50~80% · 优 ≥80% · 竖线 = 同类中位 50%
      </p>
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
  &__kpi {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--space-2);
    margin-bottom: var(--space-3);
  }

  &__kpi-cell {
    display: flex;
    flex-direction: column;
    gap: 4px;
    padding: var(--space-2) var(--space-3);
    background: var(--bg-muted);
    border-radius: var(--radius-md);
  }

  &__kpi-label {
    font-size: var(--text-label);
    line-height: 1.4;
    color: var(--text-tertiary-ink);
  }

  &__kpi-value {
    font-size: var(--text-small);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);

    &--brand {
      color: var(--chart-01, var(--brand-500));
    }
  }

  &__kpi-unit {
    font-size: var(--text-label);
    font-weight: 400;
    color: var(--text-tertiary-ink);
  }

  &__wrap {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  &__chart {
    width: 100%;
    height: 280px;
  }

  &__bullets {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 0;
    margin: 0;
    list-style: none;
  }

  &__bullet {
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

  &__bullet-label {
    color: var(--text-secondary);
    white-space: nowrap;
  }

  &__bullet-track {
    position: relative;
    display: flex;
    height: 12px;
    overflow: hidden;
    background: var(--bg-muted);
    border-radius: var(--radius-pill);
  }

  &__bullet-band {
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

  &__bullet-bar {
    position: absolute;
    top: 2px;
    left: 0;
    height: 8px;
    background: var(--chart-01, var(--brand-500));
    border-radius: var(--radius-pill);

    &.is-weak {
      background: var(--warning-500, var(--chart-01, var(--brand-500)));
    }
  }

  &__bullet-median {
    position: absolute;
    top: 0;
    left: 50%;
    width: 2px;
    height: 100%;
    background: var(--text-primary);
  }

  &__bullet-rank {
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

  &__foot {
    margin: var(--space-3) 0 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-tertiary-ink);
  }
}
</style>
