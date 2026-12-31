<!--
  分析页与数据页内容（#4167，design.md §8.1 / §8.7 / §9.3）：
  按 section 渲染 return / drawdown / timing / source，图表卡片带来源与读图、
  时间窗口分段切换、主图与回撤图十字准线联动、表格排序及行-图高亮。
-->
<template>
  <div class="rac">
    <template v-if="section === 'return'">
      <ReportMiniBox
        title="累计净值 vs 比较基准"
        sub="起点 = 1；只算共同交易日，停牌日不补 0"
        :src="srcLine"
        :mini="`任职以来${navTotal != null && benchTotal != null && navTotal >= benchTotal ? '跑赢' : '跑输'}基准 ${Math.abs(((navTotal || 0) - (benchTotal || 0)) * 100).toFixed(2)} 个百分点。`"
        :windows="windows"
        :active-window="windowKey"
        @update:active-window="emit('update:windowKey', $event)"
      >
        <ReportChart
          :categories="slicedNavCats"
          :series="slicedNavSeries"
          :height="320"
          unit=""
          :digits="2"
          group="manager-timeline"
        />
      </ReportMiniBox>
      <ManagerNarrativeBlock
        :narrative="narrative"
        section-id="return"
        :label="narrativeLabel"
        :fund-names="report.fund_names"
      />
    </template>

    <template v-else-if="section === 'drawdown'">
      <ReportMiniBox
        title="回撤深度与修复"
        sub="从历史高点向下的跌幅面积"
        :src="`本地库日频净值；${report.drawdown.basis}`"
        mini="曲线从高点向下累计，回到 0 才算修复；面积越深、修复越久，持有体验越煎熬。"
        :windows="windows"
        :active-window="windowKey"
        @update:active-window="emit('update:windowKey', $event)"
      >
        <ReportChart
          :categories="slicedDdCats"
          :series="slicedDdSeries"
          :height="240"
          inverted
          group="manager-timeline"
        />
      </ReportMiniBox>
      <ManagerNarrativeBlock
        :narrative="narrative"
        section-id="drawdown"
        :label="narrativeLabel"
        :fund-names="report.fund_names"
      />
    </template>

    <template v-else-if="section === 'timing'">
      <ReportMiniBox
        title="滚动 252 个交易日累计超额"
        sub="复利后相减，不是日均 × 天数"
        src="本地库日频净值与基准；本报告计算"
        :mini="timingHeading"
      >
        <ReportChart
          :categories="rollingCats"
          :series="rollingSeries"
          :height="220"
          zero-line
        />
      </ReportMiniBox>
      <ReportMiniBox
        title="分年度收益与超额"
        sub="点击表头排序；悬停行高亮图中对应年度"
        src="本地库年度收益；不完整年度已标注"
        :mini="`${(series?.annual || []).length} 个年度样本，超额为正的年份 ${positiveYears} 个。`"
      >
        <ReportChart
          ref="annualChart"
          :categories="annualCats"
          :series="annualSeries"
          :height="240"
        />
        <ReportDataTable
          :columns="annualColumns"
          :rows="annualRows"
          @hover="onAnnualHover"
        />
      </ReportMiniBox>
      <ReportExcessShape :shape="report.excess_shape" />
      <ManagerNarrativeBlock
        :narrative="narrative"
        section-id="timing"
        :label="narrativeLabel"
        :fund-names="report.fund_names"
      />
    </template>

    <template v-else>
      <ReportMiniBox
        title="因子暴露 β 与 t 值"
        sub="年化 α 扣除了市场、成长价值、大小盘三种风格"
        :src="`本地库因子回归；${report.attribution.basis}`"
        :mini="sourceHeading"
      >
        <ReportDataTable
          :columns="betaColumns"
          :rows="betaRowsTable"
          @hover="onBetaHover"
        />
      </ReportMiniBox>
      <ReportMiniBox
        title="风格象限：月均超额与胜率"
        sub="均值必须与胜率一起看，少数月份大赚会把均值拉正"
        :src="`本地库风格象限统计；${report.quadrants.basis}`"
        mini="格子内为月均超额，结合胜率判断稳定性；悬停象限或气泡双向高亮。"
      >
        <div class="rac__quad">
          <div
            v-for="cell in report.quadrants.cells || []"
            :key="cell.key"
            :class="['rac__quad-cell', { 'is-sel': hoverKey === cell.key }]"
            @mouseenter="hoverKey = cell.key"
            @mouseleave="hoverKey = ''"
          >
            <span class="rac__quad-label">{{ cell.label }}</span>
            <span
              class="rac__quad-value"
              :style="{ color: excessColor(cell.mean_excess) }"
            >
              {{ fmt(cell.mean_excess, 2, true) }}%
            </span>
            <span class="rac__quad-meta">
              {{ cell.months }} 个月 · 胜率
              {{
                cell.win_rate == null ? "—" : `${Math.round(cell.win_rate)}%`
              }}
            </span>
          </div>
        </div>
        <ReportOpinionMap
          :cells="report.quadrants.cells || []"
          :selected-key="hoverKey"
          @select="hoverKey = $event"
        />
      </ReportMiniBox>
      <ManagerNarrativeBlock
        :narrative="narrative"
        section-id="source"
        :label="narrativeLabel"
        :fund-names="report.fund_names"
      />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import type {
  ManagerDeepAnalysisResult,
  ManagerNarrativePayload,
  ManagerSeriesResult
} from "@/api/products";
import type { ReportWindowKey } from "../composables/useManagerReportView";
import {
  excessColor,
  fmt,
  useManagerReportPresentation
} from "../composables/useManagerReport";
import { sliceReportWindow } from "../composables/useManagerReportView";
import ManagerNarrativeBlock from "./ManagerNarrativeBlock.vue";
import ReportChart from "./ReportChart.vue";
import ReportDataTable, { type ReportColumn } from "./ReportDataTable.vue";
import ReportExcessShape from "./ReportExcessShape.vue";
import ReportMiniBox from "./ReportMiniBox.vue";
import ReportOpinionMap from "./ReportOpinionMap.vue";

defineOptions({ name: "ReportAnalysisContent" });

const props = defineProps<{
  section: "return" | "drawdown" | "timing" | "source";
  report: ManagerDeepAnalysisResult;
  series: ManagerSeriesResult | null;
  narrative: ManagerNarrativePayload | null;
  narrativeLabel: string;
  windowKey: ReportWindowKey;
  windows: Array<{ key: ReportWindowKey; label: string }>;
}>();

const emit = defineEmits<{
  (e: "update:windowKey", key: ReportWindowKey): void;
}>();

const {
  navTotal,
  benchTotal,
  rollingCats,
  rollingSeries,
  annualCats,
  annualSeries,
  betaRows,
  timingHeading,
  sourceHeading
} = useManagerReportPresentation(
  computed(() => props.report),
  computed(() => props.series)
);

const annualChart = ref<{ chart?: unknown } | null>(null);
const hoverKey = ref("");

const srcLine = computed(
  () =>
    `本地库日频净值；${props.series?.benchmark?.label || props.series?.benchmark?.code || "—"}；${props.series?.basis || ""}`
);

const slicedNavCats = computed(() =>
  sliceReportWindow(props.series?.nav, props.windowKey).map(x => x[0])
);
const slicedNavSeries = computed(() => {
  const rows = sliceReportWindow(props.series?.nav, props.windowKey);
  const bench = new Map(props.series?.bench || []);
  return [
    { name: "本基金", data: rows.map(x => x[1]), colorVar: "--brand-600" },
    {
      name:
        props.series?.benchmark?.label ||
        props.series?.benchmark?.code ||
        "基准",
      data: rows.map(x => bench.get(x[0]) ?? null),
      colorVar: "--text-tertiary",
      dashed: true
    }
  ];
});
const slicedDdCats = computed(() =>
  sliceReportWindow(props.series?.drawdown, props.windowKey).map(x => x[0])
);
const slicedDdSeries = computed(() => [
  {
    name: "回撤",
    data: sliceReportWindow(props.series?.drawdown, props.windowKey).map(
      x => x[1]
    ),
    colorVar: "--color-fall",
    area: true
  }
]);

const positiveYears = computed(
  () => (props.series?.annual || []).filter(r => (r.excess || 0) > 0).length
);

const annualColumns: ReportColumn[] = [
  { key: "year", label: "年度", sortable: true, sortValue: "yearNum" },
  {
    key: "fund",
    label: "基金",
    numeric: true,
    sortable: true,
    format: r => `${fmt(Number(r.fund), 2)}%`
  },
  {
    key: "bench",
    label: "基准",
    numeric: true,
    sortable: true,
    format: r => `${fmt(Number(r.bench), 2)}%`
  },
  {
    key: "excess",
    label: "超额",
    numeric: true,
    sortable: true,
    format: r => `${fmt(Number(r.excess), 2, true)}%`
  },
  { key: "days", label: "交易日", numeric: true, sortable: true }
];
const annualRows = computed<Array<Record<string, unknown>>>(() =>
  (props.series?.annual || []).map(r => ({
    ...r,
    id: String(r.year),
    yearNum: Number(r.year),
    year: r.partial ? `${r.year}（不完整年度）` : String(r.year)
  }))
);

const betaColumns: ReportColumn[] = [
  { key: "label", label: "因子" },
  {
    key: "beta",
    label: "暴露 β",
    numeric: true,
    sortable: true,
    format: r => fmt(Number(r.beta), 2)
  },
  {
    key: "t",
    label: "t 值",
    numeric: true,
    sortable: true,
    format: r => fmt(Number(r.t), 2)
  }
];
const betaRowsTable = computed<Array<Record<string, unknown>>>(() =>
  betaRows.value.map(r => ({ ...r, id: r.key }))
);

function dispatchHighlight(seriesName?: string) {
  const chart = annualChart.value?.chart as
    { dispatchAction: (action: unknown) => void } | undefined;
  if (!chart) return;
  chart.dispatchAction(
    seriesName ? { type: "highlight", seriesName } : { type: "downplay" }
  );
}

function onAnnualHover(row: Record<string, unknown> | null) {
  hoverKey.value = String(row?.id || "");
  dispatchHighlight(row ? "本基金" : undefined);
}

function onBetaHover(row: Record<string, unknown> | null) {
  hoverKey.value = String(row?.key || "");
}
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.rac {
  display: grid;
  gap: var(--space-3);
}

.rac__quad {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-2);
}

.rac__quad-cell {
  display: grid;
  gap: 2px;
  padding: var(--space-3);
  background: var(--bg-page);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-xs);
}

.rac__quad-cell.is-sel {
  border-color: var(--brand-600);
}

.rac__quad-label,
.rac__quad-meta {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.rac__quad-value {
  font-family: var(--font-number);
  font-size: var(--text-num-strong);
  font-weight: 500;
}

@include bp.below("lg") {
  .rac__quad {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
