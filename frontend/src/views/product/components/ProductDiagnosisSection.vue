<!--
  基金体检 / 证据卡（#1942 → 2026-12-23 迁入「高级洞察 Pro」付费框，#1944 补情景分布）。

  只呈现事实与口径，不输出评分、买卖指令或方向建议；固定带「客观参考，非投资建议」。
  端点 `/api/products/pro-diagnosis/` 由后端 `@require_pro_feature('pro-diagnosis')` 拦截：
  未开通家庭回 403 + error_code=1007，本块渲染权益未开通态（与故障分开，见 proEntitlement.ts）。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { fetchProDiagnosis, type FundDiagnosisResult } from "@/api/products";
import ProductProEntitlementNotice from "./ProductProEntitlementNotice.vue";
import {
  classifyProPanelFailure,
  type ProPanelFailure
} from "./proEntitlement";
import {
  benchmarkLayerViews,
  diagnosisSummary,
  feeLedgerLines,
  levelLabel,
  redeemLadderRows,
  scenarioView
} from "./diagnosisModel";

const props = defineProps<{ symbol: string }>();

const loading = ref(false);
/** 失败态三选一（`none` / `entitlement` / `error`），判据见 `proEntitlement.ts` */
const failure = ref<ProPanelFailure>("none");
const data = ref<FundDiagnosisResult | null>(null);

const summary = computed(() =>
  data.value ? diagnosisSummary(data.value) : null
);
const layers = computed(() =>
  data.value ? benchmarkLayerViews(data.value) : []
);
const ladder = computed(() => (data.value ? redeemLadderRows(data.value) : []));
const feeLines = computed(() => (data.value ? feeLedgerLines(data.value) : []));
const scenario = computed(() => (data.value ? scenarioView(data.value) : null));

async function load() {
  if (!props.symbol) return;
  loading.value = true;
  failure.value = "none";
  data.value = null;
  try {
    const res = await fetchProDiagnosis(props.symbol);
    data.value = res.data;
  } catch (error) {
    // 权益未开通（403 + error_code=1007）≠ 故障：前者讲边界、后者讲「稍后再试」
    failure.value = classifyProPanelFailure(error);
  } finally {
    loading.value = false;
  }
}

watch(() => props.symbol, load, { immediate: true });
</script>

<template>
  <section class="diagnosis-section">
    <header class="diagnosis-section__head">
      <h3 class="diagnosis-section__heading">基金体检</h3>
      <p class="diagnosis-section__info">
        只列客观事实与阈值信号：红旗、仓位/集中度/跟踪偏离、赎回费阶梯、持有成本与情景分布。
        不评价基金好坏，不构成投资建议。
      </p>
    </header>

    <p v-if="loading" class="diagnosis-section__state" role="status">
      正在读取体检证据卡…
    </p>

    <ProductProEntitlementNotice
      v-else-if="failure === 'entitlement'"
      subject="基金体检"
    />

    <p v-else-if="failure === 'error'" class="diagnosis-section__state">
      体检证据卡暂时取不到，稍后再来看看
    </p>

    <p v-else-if="!data" class="diagnosis-section__state">
      暂无可展示的体检数据
    </p>

    <template v-else>
      <p v-if="summary" class="diagnosis-section__summary">
        {{ summary.text }}
      </p>

      <section class="diagnosis-section__group">
        <h4 class="diagnosis-section__title">红旗信号</h4>
        <p v-if="!data.red_flags.available" class="diagnosis-section__empty">
          {{ data.red_flags.reason }}
        </p>
        <p
          v-else-if="!data.red_flags.items.length"
          class="diagnosis-section__empty"
        >
          未触发本地可算红旗信号
        </p>
        <ul v-else class="diagnosis-section__flags">
          <li
            v-for="flag in data.red_flags.items"
            :key="flag.id"
            class="diagnosis-section__flag"
          >
            <span class="diagnosis-section__level" :class="`is-${flag.level}`">
              {{ levelLabel(flag.level) }}
            </span>
            <div>
              <p class="diagnosis-section__flag-title">{{ flag.title }}</p>
              <p class="diagnosis-section__flag-detail">{{ flag.detail }}</p>
            </div>
          </li>
        </ul>
        <p
          v-for="check in data.red_flags.unavailable_checks"
          :key="check.id"
          class="diagnosis-section__note"
        >
          {{ check.reason }}
        </p>
      </section>

      <section class="diagnosis-section__group">
        <h4 class="diagnosis-section__title">基准偏离三层</h4>
        <p
          v-if="!data.benchmark_deviation.available"
          class="diagnosis-section__empty"
        >
          {{ data.benchmark_deviation.reason }}
        </p>
        <template v-else>
          <p class="diagnosis-section__note">
            类别代理基准：{{ data.benchmark_deviation.benchmark.name ?? "—" }}
            <template v-if="data.benchmark_deviation.benchmark.matched_by">
              （{{ data.benchmark_deviation.benchmark.matched_by }}）
            </template>
          </p>
          <p
            v-if="data.benchmark_deviation.benchmark.contract_text"
            class="diagnosis-section__note"
          >
            合同基准原文：{{ data.benchmark_deviation.benchmark.contract_text }}
          </p>
          <div
            v-for="layer in layers"
            :key="layer.key"
            class="diagnosis-section__layer"
          >
            <p class="diagnosis-section__layer-title">{{ layer.title }}</p>
            <template v-if="layer.available">
              <p
                v-for="(line, index) in layer.lines"
                :key="index"
                class="diagnosis-section__line"
              >
                {{ line }}
              </p>
            </template>
            <p v-else class="diagnosis-section__empty">{{ layer.reason }}</p>
          </div>
        </template>
      </section>

      <section class="diagnosis-section__group">
        <h4 class="diagnosis-section__title">持有成本账</h4>
        <p v-if="!data.fee_ledger.available" class="diagnosis-section__empty">
          {{ data.fee_ledger.reason }}
        </p>
        <template v-else>
          <ul v-if="ladder.length" class="diagnosis-section__ladder">
            <li v-for="(row, index) in ladder" :key="index">
              <span>{{ row.condition }}</span>
              <span class="diagnosis-section__ladder-rate">{{ row.rate }}</span>
            </li>
          </ul>
          <p
            v-for="(line, index) in feeLines"
            :key="index"
            class="diagnosis-section__line"
          >
            {{ line }}
          </p>
        </template>
      </section>

      <section class="diagnosis-section__group">
        <h4 class="diagnosis-section__title">情景分布</h4>
        <template v-if="scenario?.available">
          <p
            v-for="(line, index) in scenario.lines"
            :key="index"
            class="diagnosis-section__line"
          >
            {{ line }}
          </p>
        </template>
        <p v-else class="diagnosis-section__empty">
          {{ scenario?.reason ?? "情景分布暂不可用" }}
        </p>
        <p
          v-for="(text, index) in data.scenario?.caveats ?? []"
          :key="`caveat-${index}`"
          class="diagnosis-section__note"
        >
          {{ text }}
        </p>
      </section>

      <p class="diagnosis-section__disclaimer">{{ data.disclaimer }}</p>
      <ul class="diagnosis-section__caveats">
        <li v-for="(text, index) in data.caveats" :key="index">{{ text }}</li>
      </ul>
    </template>
  </section>
</template>

<style scoped>
.diagnosis-section {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-3);
  font-size: var(--text-label);
  background: var(--bg-muted);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
}

.diagnosis-section__head {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.diagnosis-section__heading {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.diagnosis-section__info {
  margin: 0;
  color: var(--text-tertiary-ink);
}

.diagnosis-section__state,
.diagnosis-section__empty,
.diagnosis-section__note,
.diagnosis-section__line,
.diagnosis-section__flag-detail,
.diagnosis-section__caveats,
.diagnosis-section__disclaimer {
  margin: 0;
  color: var(--text-tertiary-ink);
}

.diagnosis-section__summary {
  font-weight: 600;
  color: var(--text-secondary);
}

.diagnosis-section__group {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.diagnosis-section__title,
.diagnosis-section__layer-title {
  margin: 0;
  font-weight: 600;
  color: var(--text-secondary);
}

.diagnosis-section__flags,
.diagnosis-section__ladder,
.diagnosis-section__caveats {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: 0;
  margin: 0;
  list-style: none;
}

.diagnosis-section__flag {
  display: flex;
  gap: var(--space-2);
  align-items: flex-start;
}

.diagnosis-section__flag-title {
  margin: 0;
  font-weight: 600;
  color: var(--text-primary);
}

.diagnosis-section__level {
  flex-shrink: 0;
  padding: 0 6px;
  font-size: var(--text-label);
  border-radius: 4px;
}

.diagnosis-section__level.is-high {
  color: var(--color-danger-ink);
  background: var(--bg-soft);
}

.diagnosis-section__level.is-mid {
  color: var(--color-warning-ink);
  background: var(--bg-soft);
}

.diagnosis-section__level.is-low {
  color: var(--text-secondary);
  background: var(--bg-soft);
}

.diagnosis-section__layer {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-left: var(--space-2);
  border-left: 2px solid var(--border-default);
}

.diagnosis-section__ladder li {
  display: flex;
  gap: var(--space-2);
  justify-content: space-between;
}

.diagnosis-section__ladder-rate {
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.diagnosis-section__disclaimer {
  font-weight: 600;
  color: var(--text-secondary);
}

.diagnosis-section__caveats {
  font-size: var(--text-label);
}
</style>
