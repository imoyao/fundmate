<!--
  综合结论页内容（#4167，design.md §5）：四张核心 KPI → 四项判据与实测 →
  核心判断。名词卡归附录、观点地图归超额来源页、叙事层不再复述关键数字与分项判断，
  同一事实只出现一次。
-->
<template>
  <div class="rsc">
    <ManagerVerdictFacts
      :report="report"
      :series="series"
      :nav-total="navTotal"
      :bench-total="benchTotal"
      :drawdown-caption="drawdownCaption"
      :alpha-caption="alphaCaption"
    />
    <div class="rsc__box">
      <h3>四项判据与实测</h3>
      <ReportJudgementCards
        :rules="report.conclusion.rules"
        :narrative="narrative"
      />
    </div>
    <ManagerNarrativeBlock
      :narrative="narrative"
      :label="narrativeLabel"
      :fund-names="report.fund_names"
    />
  </div>
</template>

<script setup lang="ts">
import type {
  ManagerDeepAnalysisResult,
  ManagerNarrativePayload,
  ManagerSeriesResult
} from "@/api/products";
import ManagerNarrativeBlock from "./ManagerNarrativeBlock.vue";
import ManagerVerdictFacts from "./ManagerVerdictFacts.vue";
import ReportJudgementCards from "./ReportJudgementCards.vue";

defineOptions({ name: "ReportSummaryContent" });

defineProps<{
  report: ManagerDeepAnalysisResult;
  series: ManagerSeriesResult | null;
  narrative: ManagerNarrativePayload | null;
  narrativeLabel: string;
  navTotal: number | null;
  benchTotal: number | null;
  drawdownCaption: string;
  alphaCaption: string;
}>();
</script>

<style lang="scss" scoped>
.rsc {
  display: grid;
  gap: var(--space-4);
}

.rsc__box {
  min-width: 0;
  padding: var(--space-4);
  background: var(--bg-page);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-card);
}

.rsc__box h3 {
  margin: 0 0 var(--space-1);
  font-size: var(--text-body);
  color: var(--text-primary);
}
</style>
