<!--
  综合结论页内容（#4167，design.md §5）：名词卡片 → 关键数字一览 →
  确定性事实与判据 → 分项判断卡 + 观点地图 → 判断层解释。
  数字全部由事实层与序列 props 透传，前端不做指标换算。
-->
<template>
  <div class="rsc">
    <ReportGlossary />
    <ReportKeyNumbers
      :nav-total="navTotal"
      :bench-total="benchTotal"
      :alpha-annual="report.attribution.alpha_annual"
      :max-drawdown="report.drawdown.max_drawdown"
      :rolling-last="rollingLast"
      :sample-days="report.attribution.n ?? null"
      :nav-points="navPoints"
      :drawdown-points="drawdownPoints"
      :rolling-points="rollingPoints"
    />
    <ManagerVerdictFacts
      :report="report"
      :series="series"
      :nav-total="navTotal"
      :bench-total="benchTotal"
      :drawdown-caption="drawdownCaption"
      :alpha-caption="alphaCaption"
    />
    <div class="rsc__grid">
      <div class="rsc__box">
        <h3>分项判断卡片</h3>
        <p class="rsc__sub">
          四要素：结论标签、为什么配、为什么不多配、何时调整
        </p>
        <ReportJudgementCards
          :rules="report.conclusion.rules"
          :narrative="narrative"
          :coverage-note="report.conclusion.coverage_note"
          :selected-key="selectedKey"
        />
      </div>
      <div class="rsc__box">
        <h3>观点地图</h3>
        <p class="rsc__sub">横轴月均超额、纵轴胜率、气泡大小 = 样本月数</p>
        <ReportOpinionMap
          :cells="report.quadrants.cells || []"
          @select="onSelect"
        />
        <p class="rsc__cap">
          来源：本地库风格象限统计；本报告计算。悬停气泡联动左侧卡片。
        </p>
      </div>
    </div>
    <ManagerNarrativeBlock
      :narrative="narrative"
      :label="narrativeLabel"
      :fund-names="report.fund_names"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import type {
  ManagerDeepAnalysisResult,
  ManagerNarrativePayload,
  ManagerSeriesResult
} from "@/api/products";
import ManagerNarrativeBlock from "./ManagerNarrativeBlock.vue";
import ManagerVerdictFacts from "./ManagerVerdictFacts.vue";
import ReportGlossary from "./ReportGlossary.vue";
import ReportJudgementCards from "./ReportJudgementCards.vue";
import ReportKeyNumbers from "./ReportKeyNumbers.vue";
import ReportOpinionMap from "./ReportOpinionMap.vue";

defineOptions({ name: "ReportSummaryContent" });

const props = defineProps<{
  report: ManagerDeepAnalysisResult;
  series: ManagerSeriesResult | null;
  narrative: ManagerNarrativePayload | null;
  narrativeLabel: string;
  navTotal: number | null;
  benchTotal: number | null;
  drawdownCaption: string;
  alphaCaption: string;
}>();

const selectedKey = ref("");
const emit = defineEmits<{ (e: "select", key: string): void }>();

function onSelect(key: string) {
  selectedKey.value = key;
  emit("select", key);
}

const rollingLast = computed(() => {
  const list = props.series?.rolling_excess || [];
  return list.length ? list[list.length - 1][1] : null;
});
const navPoints = computed(() => props.series?.nav);
const drawdownPoints = computed(() => props.series?.drawdown);
const rollingPoints = computed(() => props.series?.rolling_excess);
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.rsc {
  display: grid;
  gap: var(--space-4);
}

.rsc__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
}

.rsc__box {
  min-width: 0;
  padding: var(--space-4);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-card);
}

.rsc__box h3 {
  margin: 0 0 var(--space-1);
  font-size: var(--text-body);
  color: var(--text-primary);
}

.rsc__sub {
  margin: 0 0 var(--space-3);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.rsc__cap {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

@include bp.below("lg") {
  .rsc__grid {
    grid-template-columns: 1fr;
  }
}
</style>
