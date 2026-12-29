<!--
  经理详情页「在管产品指标矩阵 + 代表作自持 + 职业生涯时间轴」（P6-3 #4196 / P7 #4197）。
  与经理深度报告 P6-2/P7 事实层同源，A/C 独立代码列示不合并；
  职业生涯时间轴与跨公司段复用 manager_career_service，不把在管任期冒充完整职业生涯。
-->
<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerEvidenceReuseResult } from "@/api/products/fundEvidence";
import {
  fmt,
  pct,
  tone
} from "@/views/manager/composables/useManagerReportEvidence";

const props = defineProps<{
  evidence: ManagerEvidenceReuseResult | null;
}>();

const rows = computed(() => props.evidence?.product_matrix?.rows ?? []);
const holding = computed(() => props.evidence?.representative_holding ?? null);
const careerSegments = computed(
  () => props.evidence?.career_timeline?.segments ?? []
);
const careerGaps = computed(() => props.evidence?.career_timeline?.gaps ?? []);
const careerReason = computed(
  () => props.evidence?.career_timeline?.reason ?? null
);
const stability = computed(() => props.evidence?.cross_company ?? null);
</script>

<template>
  <section v-if="evidence" class="mgr-evidence">
    <div class="mgr-evidence__head">
      <h3 class="mgr-evidence__title">在管产品指标矩阵</h3>
      <span class="mgr-evidence__note">A / C 份额按独立代码列示，不合并</span>
    </div>

    <p v-if="!rows.length" class="mgr-evidence__note">
      {{ evidence.product_matrix?.reason || "暂无可展示的在管产品矩阵。" }}
    </p>
    <div v-else class="mgr-evidence__scroll">
      <table class="detail-table detail-table--fixed mgr-evidence__table">
        <thead>
          <tr>
            <th>基金</th>
            <th class="detail-table__num">任期年化</th>
            <th class="detail-table__num">最大回撤</th>
            <th class="detail-table__num">规模(亿)</th>
            <th class="detail-table__num">机构占比</th>
            <th>经理自持区间</th>
            <th class="detail-table__num">年化费率</th>
            <th class="detail-table__num">同类分位</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in rows"
            :key="row.fund_code"
            :title="row.reason || undefined"
          >
            <td>
              {{ row.fund_name || row.fund_code }}
              <span class="mgr-evidence__code">{{ row.fund_code }}</span>
            </td>
            <td
              class="detail-table__num"
              :class="tone(row.tenure_annual_return)"
            >
              {{ pct(row.tenure_annual_return) }}
            </td>
            <td class="detail-table__num">{{ pct(row.max_drawdown) }}</td>
            <td class="detail-table__num">{{ fmt(row.net_assets_yi, 2) }}</td>
            <td class="detail-table__num">{{ pct(row.institution_ratio) }}</td>
            <td>{{ row.manager_holding_range || "—" }}</td>
            <td class="detail-table__num">
              {{ pct(row.total_operating_fee_pct) }}
            </td>
            <td class="detail-table__num">
              {{
                row.peer_return_percentile === null
                  ? "—"
                  : `${fmt(row.peer_return_percentile, 0)}%`
              }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="holding" class="mgr-evidence__holding">
      代表作自持区间（{{ holding.period || "—" }}）：<strong>{{
        holding.range_text
      }}</strong>
      <span class="mgr-evidence__note"
        >（{{ holding.unit }}，定期报告按区间披露，不折算精确占比）</span
      >
    </div>
    <p v-else class="mgr-evidence__note">
      {{
        evidence.representative_fund_code
          ? "代表作定期报告未披露经理自持份额区间。"
          : "暂无代表作自持数据。"
      }}
    </p>

    <div class="mgr-evidence__career">
      <h4 class="mgr-evidence__title">职业生涯任职段</h4>
      <p v-if="!careerSegments.length" class="mgr-evidence__note">
        {{ careerReason || "本地暂无该经理的跨公司任职段。" }}
      </p>
      <template v-else>
        <div
          v-for="(seg, idx) in careerSegments"
          :key="seg.stint_key"
          class="mgr-evidence__band"
          :class="`is-band-${idx % 4}`"
        >
          <span class="mgr-evidence__band-name">{{ seg.company_name }}</span>
          <span
            >{{ seg.start_date || "未知" }} → {{ seg.end_date || "至今" }}</span
          >
          <span class="detail-table__num">
            年化
            {{ seg.available ? pct(seg.metrics.annualized_return_pct) : "—" }}
          </span>
          <span class="detail-table__num">
            回撤 {{ seg.available ? pct(seg.metrics.max_drawdown_pct) : "—" }}
          </span>
          <span v-if="!seg.available" class="mgr-evidence__note">
            {{
              seg.reason === "no_public_nav"
                ? "无公开净值，收益留空"
                : "无历任基金记录"
            }}
          </span>
        </div>
        <p
          v-for="(gap, idx) in careerGaps"
          :key="`${gap.kind}-${gap.start}-${idx}`"
          class="mgr-evidence__note"
        >
          断点：{{ gap.start || "起点" }} → {{ gap.end || "终点" }} ·
          {{
            gap.reason === "no_public_nav"
              ? "无公开净值，不硬连"
              : "日期空档，水平延续"
          }}
        </p>
        <p v-if="stability?.narrative" class="mgr-evidence__note">
          跨公司稳定性：{{ stability.narrative }}。{{ stability.disclaimer }}
        </p>
      </template>
    </div>
    <BasisTip
      class="mgr-evidence__basis"
      :text="evidence.basis"
      aria-label="矩阵口径说明"
    />
  </section>
</template>

<style scoped>
.mgr-evidence {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.mgr-evidence__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
}

.mgr-evidence__title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.mgr-evidence__note {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.mgr-evidence__scroll {
  overflow-x: auto;
}

.mgr-evidence__table td.is-up {
  color: var(--color-rise-ink);
}

.mgr-evidence__table td.is-down {
  color: var(--color-fall-ink);
}

.mgr-evidence__code {
  margin-left: var(--space-1);
  color: var(--text-tertiary-ink);
}

.mgr-evidence__holding {
  font-size: var(--text-label);
  color: var(--text-primary);
}

.mgr-evidence__career {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.mgr-evidence__band {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  padding: var(--space-2);
  font-size: var(--text-label);
  border-left: 4px solid var(--border-light);
}

.mgr-evidence__band.is-band-0 {
  border-left-color: var(--brand-500);
}

.mgr-evidence__band.is-band-1 {
  border-left-color: var(--color-rise-ink);
}

.mgr-evidence__band.is-band-2 {
  border-left-color: var(--color-fall-ink);
}

.mgr-evidence__band.is-band-3 {
  border-left-color: var(--text-tertiary-ink);
}

.mgr-evidence__band-name {
  font-weight: 600;
  color: var(--text-primary);
}

.mgr-evidence__basis {
  align-self: flex-end;
  margin: 0;
}
</style>
