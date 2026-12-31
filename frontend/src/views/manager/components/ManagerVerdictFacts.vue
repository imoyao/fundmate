<!-- 结论节的确定性事实区（四张核心 KPI），判据与解读统一由 ReportJudgementCards 承载。 -->
<template>
  <div class="rpt__facts">
    <div class="rpt__kpis">
      <MetricCard
        title="任职以来"
        :value="pctPoint(navTotal)"
        unit="%"
        :caption="`${series?.points?.nav ?? 0} 个净值点`"
        featured
      />
      <MetricCard
        title="同期基准"
        :value="pctPoint(benchTotal)"
        unit="%"
        :caption="series?.benchmark?.label || series?.benchmark?.code || '—'"
      />
      <MetricCard
        title="年化 α"
        :value="fmt(report.attribution.alpha_annual, 2)"
        unit="%"
        :caption="alphaCaption"
      />
      <MetricCard
        title="最大回撤"
        :value="fmt(report.drawdown.max_drawdown, 2)"
        unit="%"
        :caption="drawdownCaption"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import type {
  ManagerDeepAnalysisResult,
  ManagerSeriesResult
} from "@/api/products";
import MetricCard from "@/components/MetricCard/index.vue";
import { fmt, pctPoint } from "../composables/useManagerReport";

defineOptions({ name: "ManagerVerdictFacts" });
defineProps<{
  report: ManagerDeepAnalysisResult;
  series: ManagerSeriesResult | null;
  navTotal: number | null;
  benchTotal: number | null;
  drawdownCaption: string;
  alphaCaption: string;
}>();
</script>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.rpt__kpis {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
}

@include bp.below("lg") {
  .rpt__kpis {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
