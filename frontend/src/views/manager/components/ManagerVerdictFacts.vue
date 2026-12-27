<!-- 结论节的确定性事实区（KPI + 判据清单），从 report.vue 拆出以守住 400 行门禁。 -->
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
    <ul class="rpt__rules">
      <li
        v-for="rule in report.conclusion.rules"
        :key="rule.key"
        :class="ruleClass(rule)"
      >
        <span class="rpt__rule-label">{{ rule.label }}</span>
        <span class="rpt__rule-obs">{{
          rule.observed || rule.reason || "—"
        }}</span>
        <span class="rpt__rule-crit">{{ rule.criterion }}</span>
      </li>
    </ul>
    <p class="rpt__note">{{ report.conclusion.coverage_note }}</p>
  </div>
</template>

<script setup lang="ts">
import type {
  ManagerDeepAnalysisResult,
  ManagerSeriesResult
} from "@/api/products";
import MetricCard from "@/components/MetricCard/index.vue";
import { fmt, pctPoint, ruleClass } from "../composables/useManagerReport";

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
  margin-bottom: var(--space-5);
}

.rpt__rules {
  padding: 0;
  margin: 0 0 var(--space-4);
  list-style: none;
}

.rpt__rules li {
  display: grid;
  grid-template-columns: 6.5em 1fr;
  gap: var(--space-1) var(--space-3);
  padding: var(--space-2) 0;
  border-bottom: 1px solid var(--border-light);
}

.rpt__rule-label {
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-primary);
}

.rpt__rule-obs {
  font-family: var(--font-number);
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.rpt__rule-crit {
  grid-column: 2;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.rpt__rules li.is-pass .rpt__rule-obs {
  color: var(--color-rise-ink);
}

.rpt__rules li.is-miss .rpt__rule-obs {
  color: var(--color-fall-ink);
}

.rpt__rules li.is-na .rpt__rule-obs {
  color: var(--text-tertiary-ink);
}

.rpt__note {
  margin: var(--space-3) 0 0;
  font-size: var(--text-label);
  line-height: 1.7;
  color: var(--text-tertiary-ink);
}

@include bp.below("lg") {
  .rpt__kpis {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
