<!--
  经理详情页「在管产品指标矩阵 + 代表作自持」（P6-3 #4196）。
  与经理深度报告 P6-2 产品矩阵同源（build_product_matrix），A/C 独立代码列示不合并；
  职业生涯时间轴与跨公司段依赖 P7（#4197），此处显式标注待补，不把在管任期冒充完整职业生涯。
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
const careerPending = computed(
  () => props.evidence?.career_timeline?.reason ?? ""
);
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
      <table class="mgr-evidence__table">
        <thead>
          <tr>
            <th>基金</th>
            <th class="is-num">任期年化</th>
            <th class="is-num">最大回撤</th>
            <th class="is-num">规模(亿)</th>
            <th class="is-num">机构占比</th>
            <th>经理自持区间</th>
            <th class="is-num">年化费率</th>
            <th class="is-num">同类分位</th>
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
            <td class="is-num" :class="tone(row.tenure_annual_return)">
              {{ pct(row.tenure_annual_return) }}
            </td>
            <td class="is-num">{{ pct(row.max_drawdown) }}</td>
            <td class="is-num">{{ fmt(row.net_assets_yi, 2) }}</td>
            <td class="is-num">{{ pct(row.institution_ratio) }}</td>
            <td>{{ row.manager_holding_range || "—" }}</td>
            <td class="is-num">{{ pct(row.total_operating_fee_pct) }}</td>
            <td class="is-num">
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

    <p v-if="careerPending" class="mgr-evidence__note">{{ careerPending }}</p>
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

.mgr-evidence__table {
  width: 100%;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  border-collapse: collapse;
}

.mgr-evidence__table th,
.mgr-evidence__table td {
  padding: var(--space-1) var(--space-2);
  text-align: left;
  white-space: nowrap;
  border-bottom: 1px solid var(--border-light);
}

.mgr-evidence__table th {
  font-weight: 500;
  color: var(--text-tertiary-ink);
}

.mgr-evidence__table td.is-num,
.mgr-evidence__table th.is-num {
  text-align: right;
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

.mgr-evidence__basis {
  align-self: flex-end;
  margin: 0;
}
</style>
