<!--
  报告页附录（#4167，design.md §2 / §11）：复核条件 + 数据来源与口径 +
  方法说明 + 名词卡片 + 局限，四段式 IA 的末页。纯展示，随只读 props 变化。
-->
<template>
  <section id="nav-review" class="rpt__sec">
    <p class="rpt__tag">07 · 附录 · 复核与口径</p>
    <h2 class="rpt__h2">复核条件不是免责声明，是「他失灵时你会先看到什么」</h2>
    <div class="rpt__mini">
      <b>小结：</b>
      <mark class="hl">{{ report.conclusion.summary }}</mark>
      复核条件与全部口径集中在本页，便于回看与核对。
    </div>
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
      :fund-names="report.fund_names"
    />
  </section>

  <footer class="rpt__foot">
    <h3 class="rpt__foot-title">数据来源与口径</h3>
    <ul>
      <li>
        净值：<b
          ><FundRef
            :code="series?.subject_fund || report.subject.fund_code"
            :name="report.subject.fund_name" /></b
        >累计净值（分红不造假跌），起点为任职窗口首日。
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
        风格参照：用「{{
          report.legs.style_label
        }}」判断偏成长还是偏价值，用「{{
          report.legs.size_label
        }}」判断偏大盘还是偏小盘；股息影响已校正（{{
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

  <section class="rpt__sec rpt__appendix">
    <p class="rpt__tag">附录 · 方法、名词与局限</p>
    <h2 class="rpt__h2">口径决定结论边界：方法、名词与局限</h2>
    <div class="rpt__appendix-grid">
      <div>
        <h3>方法说明</h3>
        <ul>
          <li>
            收益与基准对齐到本基金交易日，停牌日不补 0；滚动超额按 252
            个交易日复利后相减。
          </li>
          <li>
            年化 α
            由市场、成长价值、小盘大盘三因子回归得出，样本偏少时附收缩区间作敏感性检验。
          </li>
          <li>
            跟踪强度判据来自确定性事实层，判断层解释须经机器质检；QC
            不过只渲染事实层。
          </li>
        </ul>
      </div>
      <div>
        <h3>局限与复核</h3>
        <ul>
          <li>历史统计与回测只说明过去，不代表未来收益，也不构成投资建议。</li>
          <li>
            公开资料仅作补充；如与定期报告口径冲突，以定期报告与本地库为准。
          </li>
          <li>
            代表作与私人决策卡需数据库层独立授权，公开态不展示具体产品推荐。
          </li>
        </ul>
      </div>
    </div>
    <ReportGlossary />
  </section>
</template>

<script setup lang="ts">
import type {
  ManagerDeepAnalysisResult,
  ManagerNarrativePayload,
  ManagerSeriesResult
} from "@/api/products";
import { fmt } from "../composables/useManagerReport";
import FundRef from "./FundRef.vue";
import ManagerNarrativeBlock from "./ManagerNarrativeBlock.vue";
import ReportGlossary from "./ReportGlossary.vue";

defineOptions({ name: "ReportTail" });
defineProps<{
  report: ManagerDeepAnalysisResult;
  series: ManagerSeriesResult | null;
  narrative: ManagerNarrativePayload | null;
  narrativeLabel: string;
}>();
</script>

<style lang="scss" scoped>
.rpt__mini {
  padding: var(--space-3) var(--space-4);
  margin: var(--space-3) 0 var(--space-4);
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--text-secondary);
  background: var(--bg-muted);
  border-radius: var(--radius-xs);
}

.rpt__mini b {
  color: var(--text-primary);
}

.rpt__mini mark.hl {
  padding: 0 2px;
  font-weight: 600;
  color: inherit;
  background: linear-gradient(transparent 58%, var(--brand-100) 58%);
}

.rpt__appendix-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-5);
  margin-bottom: var(--space-4);
}

.rpt__appendix-grid h3 {
  margin: 0 0 var(--space-2);
  font-size: var(--text-body);
  color: var(--text-primary);
}

.rpt__appendix-grid ul {
  padding-left: 1.2em;
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.8;
  color: var(--text-secondary);
}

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
