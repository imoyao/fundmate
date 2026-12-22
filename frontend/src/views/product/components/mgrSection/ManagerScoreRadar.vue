<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import echarts from "@/plugins/echarts";
import { useEchartsLifecycle } from "@/composables/echarts/useEchartsLifecycle";
import { getCssVar, getCssVarWithAlpha } from "@/composables/echarts/theme";
import type { HtbrScorePayload, ManagerScoreDimension } from "@/api/products";
import ManagerScoreBullets from "./ManagerScoreBullets.vue";
import { percentText, rankText } from "./mgrModel";

/**
 * 华泰经理评分（2026-12-22 可视化改造，同日二次修订）：
 * 顶部两张 KPI（同类排名 / 超越同类）+ 六边形雷达（只画 6 能力）+ 子弹图明细。
 * 宽容器下雷达与子弹图**左右并排**，窄容器上下堆叠（见文件末 `@container`）。
 *
 * ## 为什么 KPI 只有两张，「综合评分」这一格被删掉了
 *
 * 上游「综合评价」确实是独立记录（`key=overall`），但它的 `percent` 由
 * `(1 − rank / peer_count) × 100` 算出——与「超越同类」是**同一个数**（owner
 * 2026-12-22 走查发现两卡同值）。此前三张卡里两张显示同一个值、还是两种精度
 * （96.3% / 96.33%），更糟的是「96.3%」被读成「96.3 分」：上游没有 0~100 的
 * 评分字段，只有名次与同类池大小。故删掉该卡，只留「名次」与「百分位」两种
 * 事实表达，不编造一个分数。
 *
 * 综合评分仍**不进雷达**：它是结论层而非第 7 个能力方向，且同类池大小与其他
 * 维度不同（3513 vs 1654），并排成 7 轴会制造「分母不可比却被并列」的误读。
 *
 * ## 雷达 / 子弹图如何分工
 *
 * - 六边形雷达只画 6 能力，顶点标百分位，另有 50% 中位虚线环——看「能力轮廓」；
 * - 子弹图明细（`ManagerScoreBullets.vue`）与雷达**同序**：背景三档带（弱/中/优）
 *   + 中心条（百分位）+ 50% 中位线，右侧标「35 / 3513」——看「每项落在同类哪一档
 *   + 精确名次」。
 *
 * `percent = (1 - rank/peer) × 100` 是同一份数据的两种表达，故两处不重复堆砌：
 * 雷达给归一化轮廓，子弹图给分档 + 名次，互补而非冗余。
 */
const props = defineProps<{ payload: HtbrScorePayload }>();

const chartRef = ref<HTMLElement | null>(null);

/** 综合评分（key=overall）——只用于顶部两张 KPI，不进雷达 */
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
    await nextTick();
    render();
  }
);
</script>

<template>
  <div class="mgr-score-radar">
    <!-- KPI：上游只给「名次 + 同类池」，percent 是它算出来的百分位，故只两格。
         曾经还有一格「综合评分」，与「超越同类」同值不同精度，2026-12-22 删除。 -->
    <div v-if="overall" class="mgr-score-radar__kpi">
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
        <span
          class="mgr-score-radar__kpi-value mgr-score-radar__kpi-value--brand"
        >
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
      <!-- 子弹图明细：与雷达同序同源。宽容器下整组落到雷达右侧，窄容器在其下方。 -->
      <ManagerScoreBullets :dimensions="abilityDims" />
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
    grid-template-columns: repeat(2, minmax(0, 1fr));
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

  /* 窄容器：雷达在上、子弹图在下（阅读顺序 = 轮廓 → 明细 → 图例）。
     宽容器：两者左右并排，见文件末 @container —— 这里**不写裸媒体查询**：
     本区块嵌在详情页卡片里，可用宽度与视口宽度不是一回事（侧栏/窄窗下
     视口够宽但容器不够），只有容器查询能判对。 */
  &__wrap {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-3);
  }

  &__chart {
    width: 100%;
    height: 280px;
  }

  &__foot {
    margin: var(--space-3) 0 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-tertiary-ink);
  }
}

/* 宽容器：雷达与子弹图左右并排。
   ⚠️ 顺序即语义：本块必须写在整个 `.mgr-score-radar` 规则**之后**——容器查询
   不改变特异性，同特异性下后写的胜出；提到前面（stylelint 的 order/order 会
   这么建议）就会被基础规则里的单列声明覆盖，并排实测静默失效。
   720px = 雷达列 420 + gap 20 + 子弹图最小可读宽 280（标签 88 + 轨道 + 名次 76）。
   雷达列取固定上限而非比例：ECharts 雷达半径按 min(宽,高) 算，列越宽只是两侧
   留白越多；固定 420 让它保持在近方形区域里，不随页面变宽被拉扁。 */
@container mgr-score (min-width: 720px) {
  .mgr-score-radar__wrap {
    grid-template-columns: 420px minmax(0, 1fr);
    gap: var(--space-5);
    align-items: center;
  }
}
</style>
