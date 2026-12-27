<!-- 报告页尾部：复核条件 + 数据来源与口径。纯展示，随报告与序列只读 props 变化。 -->
<template>
  <section id="nav-review" class="rpt__sec">
    <p class="rpt__tag">06 · 什么时候该重新看</p>
    <h2 class="rpt__h2">复核条件不是免责声明，是「他失灵时你会先看到什么」</h2>
    <ul class="rpt__review">
      <li>
        <b
          >升级到「{{
            report.review_conditions.upgrade.target_label || "—"
          }}」还差什么</b
        >
        <span>{{ report.review_conditions.upgrade.note }}</span>
        <span
          v-for="gap in report.review_conditions.upgrade.gaps || []"
          :key="gap.key"
          class="rpt__review-gap"
        >
          {{ gap.label }}：{{ gap.observed || gap.reason || gap.criterion }}
        </span>
      </li>
      <li>
        <b>下调信号</b>
        <span>{{ report.review_conditions.downgrade.note }}</span>
        <span
          v-for="sig in report.review_conditions.downgrade.signals || []"
          :key="sig.key"
          class="rpt__review-gap"
        >
          {{ sig.label }}：{{ sig.criterion }}
        </span>
      </li>
    </ul>
    <ManagerNarrativeBlock
      :narrative="narrative"
      section-id="review"
      :label="narrativeLabel"
    />
  </section>

  <footer class="rpt__foot">
    <h3 class="rpt__foot-title">数据来源与口径</h3>
    <ul>
      <li>
        净值：<b>{{ series?.subject_fund }}</b>
        累计净值（分红不造假跌），起点为任职窗口首日。
      </li>
      <li>
        比较基准：<b>{{
          series?.benchmark?.label || series?.benchmark?.code
        }}</b
        >（{{
          report.legs.market_label || report.legs.market
        }}），当前对比方案为「{{ report.legs.label }}」。
      </li>
      <li>
        风格参照：成长价值为 {{ report.legs.style_label }}，小盘为
        {{ report.legs.size_label }}，股息漂移已校正（{{
          fmt(report.attribution.style_div_drift_annual, 2)
        }}%/年）。
      </li>
      <li>{{ series?.basis }}</li>
      <li v-if="series?.points?.dropped">
        异常点：已剔除 {{ series.points.dropped }} 个单日涨跌超过 ±30%
        的脏点（剔除后不做插值）。
      </li>
    </ul>
    <p class="rpt__foot-note">本页所有数字由本地库计算，不构成投资建议。</p>
  </footer>
</template>

<script setup lang="ts">
import type {
  ManagerDeepAnalysisResult,
  ManagerNarrativePayload,
  ManagerSeriesResult
} from "@/api/products";
import { fmt } from "../composables/useManagerReport";
import ManagerNarrativeBlock from "./ManagerNarrativeBlock.vue";

defineOptions({ name: "ReportTail" });
defineProps<{
  report: ManagerDeepAnalysisResult;
  series: ManagerSeriesResult | null;
  narrative: ManagerNarrativePayload | null;
  narrativeLabel: string;
}>();
</script>

<style lang="scss" scoped>
.rpt__review {
  padding: 0;
  margin: 0 0 var(--space-4);
  list-style: none;
}

.rpt__review li {
  display: grid;
  gap: var(--space-1);
  padding: var(--space-2) 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
  border-bottom: 1px solid var(--border-light);
}

.rpt__review-gap {
  padding-left: var(--space-3);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.rpt__review b {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.rpt__foot {
  padding-top: var(--space-6);
  font-size: var(--text-label);
  line-height: 1.8;
  color: var(--text-tertiary-ink);
}

.rpt__foot-title {
  margin: 0 0 var(--space-3);
  font-size: var(--text-heading);
  font-weight: 500;
  color: var(--text-primary);
}

.rpt__foot ul {
  padding-left: 1.1em;
  margin: 0;
}

.rpt__foot-note {
  margin-top: var(--space-4);
}
</style>
