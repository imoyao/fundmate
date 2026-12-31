<!--
  基金详情页「持有人与利润」模块（P6-3 #4196）。

  与 `ProductProfitPanel.vue`（用户账户累计已实现盈亏）明确区分口径：
  本模块是基金层面公开披露事实（定期报告正文与 F10 持有人结构），
  不计算账户收益、不引入买卖口吻；缺失字段显式留空 + reason，不填 0、不估算。
  与经理深度报告共用后端 `services/product/product_evidence.build_fund_holder_profit` 单一真相源。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import {
  getFundEvidence,
  type FundHolderProfitResult
} from "@/api/products/fundEvidence";
import {
  feeTurnoverRows,
  holderFactRows,
  institutionTrendRows,
  returnCaliberRows,
  scaleFactRows,
  type FactRow
} from "./holderProfitFacts";

const props = defineProps<{ symbol: string }>();

const loading = ref(false);
const data = ref<FundHolderProfitResult | null>(null);
const failed = ref(false);

async function load() {
  if (!props.symbol) return;
  loading.value = true;
  failed.value = false;
  try {
    const res = await getFundEvidence(props.symbol);
    data.value = res.data;
  } catch {
    data.value = null;
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

watch(() => props.symbol, load, { immediate: true });

const blocks = computed<
  Array<{ key: string; title: string; rows: FactRow[]; note?: string }>
>(() => {
  if (!data.value) return [];
  return [
    {
      key: "holders",
      title: "持有人结构",
      rows: holderFactRows(data.value),
      note: data.value.holder_structure?.manager_holding_reason || undefined
    },
    {
      key: "return-caliber",
      title: "基金层面收益口径",
      rows: returnCaliberRows(data.value),
      note: data.value.fund_return_caliber?.basis
    },
    {
      key: "scale",
      title: "规模三分解",
      rows: scaleFactRows(data.value),
      note: data.value.profit_fees?.scale_decomposition?.basis
    },
    {
      key: "fees",
      title: "费用与换手",
      rows: feeTurnoverRows(data.value),
      note: data.value.profit_fees?.trading_discipline?.basis
    }
  ].filter(block => block.rows.length > 0);
});

const trend = computed(() => institutionTrendRows(data.value));
const completeness = computed(() => data.value?.evidence_completeness ?? null);
</script>

<template>
  <CardBlock class="holder-profit-section">
    <SectionHeader title="持有人与利润" />

    <p v-if="loading" class="holder-profit-section__hint">
      正在读取定期报告持有人与利润数据…
    </p>
    <p v-else-if="failed" class="holder-profit-section__hint">
      定期报告数据暂时取不到，请稍后重试。
    </p>
    <p v-else-if="!data || !data.available" class="holder-profit-section__hint">
      {{ data?.reason || "本地暂无该基金的定期报告持有人与利润扩展指标。" }}
    </p>

    <template v-else>
      <div class="holder-profit-section__meta">
        <span>报告期：{{ data.period || "—" }}</span>
        <span v-if="completeness">
          证据完备度：{{ completeness.covered }} /
          {{ completeness.total }}（仅表示数据覆盖，非投资评分）
        </span>
      </div>

      <div v-if="trend.length" class="holder-profit-section__trend">
        <div class="holder-profit-section__trend-title">
          机构占比趋势（占总份额 %）
        </div>
        <div
          v-for="row in trend"
          :key="row.period"
          class="holder-profit-section__trend-row"
        >
          <span class="holder-profit-section__trend-period">{{
            row.period
          }}</span>
          <div class="holder-profit-section__track">
            <div
              class="holder-profit-section__bar"
              :style="{ width: row.width }"
            />
          </div>
          <span class="holder-profit-section__trend-val">
            {{
              row.institution_ratio === null
                ? "—"
                : `${row.institution_ratio.toFixed(2)}%`
            }}
          </span>
        </div>
      </div>

      <div class="holder-profit-section__grid">
        <section
          v-for="block in blocks"
          :key="block.key"
          class="holder-profit-section__block"
        >
          <h3 class="holder-profit-section__block-title">{{ block.title }}</h3>
          <dl class="holder-profit-section__facts">
            <div
              v-for="row in block.rows"
              :key="row.label"
              class="holder-profit-section__fact"
            >
              <dt>{{ row.label }}</dt>
              <dd :class="row.tone" :title="row.hint || undefined">
                {{ row.value }}
              </dd>
            </div>
          </dl>
          <p v-if="block.note" class="holder-profit-section__note">
            {{ block.note }}
          </p>
        </section>
      </div>

      <p
        v-if="completeness?.missing?.length"
        class="holder-profit-section__note"
      >
        未披露项：{{ completeness.missing.join(" / ") }}；缺失字段保持为空，不以
        0 或估算值回填。
      </p>
      <BasisTip
        class="holder-profit-section__basis"
        :text="data.account_caliber_note"
        aria-label="口径区分说明"
      />
    </template>
  </CardBlock>
</template>

<style scoped>
.holder-profit-section {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.holder-profit-section__hint,
.holder-profit-section__note {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.holder-profit-section__meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.holder-profit-section__trend {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.holder-profit-section__trend-title,
.holder-profit-section__block-title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.holder-profit-section__trend-row {
  display: grid;
  grid-template-columns: 88px 1fr 64px;
  gap: var(--space-2);
  align-items: center;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
}

.holder-profit-section__trend-period,
.holder-profit-section__trend-val {
  color: var(--text-tertiary-ink);
}

.holder-profit-section__trend-val {
  text-align: right;
}

.holder-profit-section__track {
  height: 8px;
  overflow: hidden;
  background: var(--border-light);
  border-radius: 4px;
}

.holder-profit-section__bar {
  height: 100%;
  background: var(--brand-500);
  border-radius: 4px;
}

.holder-profit-section__grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: var(--space-4);
}

.holder-profit-section__block {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.holder-profit-section__facts {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  margin: 0;
}

.holder-profit-section__fact {
  display: flex;
  gap: var(--space-3);
  justify-content: space-between;
  font-size: var(--text-label);
}

.holder-profit-section__fact dt {
  color: var(--text-tertiary-ink);
}

.holder-profit-section__fact dd {
  margin: 0;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
  text-align: right;
}

.holder-profit-section__fact dd.is-up {
  color: var(--color-rise-ink);
}

.holder-profit-section__fact dd.is-down {
  color: var(--color-fall-ink);
}

.holder-profit-section__basis {
  align-self: flex-end;
  margin: 0;
}
</style>
