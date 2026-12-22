<!--
  详情页「基金体检 / 证据卡」（#1942）：红旗信号 → 基准偏离三层拆解 → 持有成本账。

  放在「业绩与风险」与「高级洞察 Pro」之间：先看已发生的数字，再看客观证据卡与阈值信号。
  只呈现事实与口径，不输出评分、买卖指令或方向建议；固定带「客观参考，非投资建议」。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { getFundDiagnosis, type FundDiagnosisResult } from "@/api/products";
import {
  benchmarkLayerViews,
  diagnosisSummary,
  feeLedgerLines,
  levelLabel,
  redeemLadderRows
} from "./diagnosisModel";

const props = defineProps<{ symbol: string }>();

const loading = ref(false);
const failed = ref(false);
const expanded = ref(true);
const data = ref<FundDiagnosisResult | null>(null);

const summary = computed(() =>
  data.value ? diagnosisSummary(data.value) : null
);
const layers = computed(() =>
  data.value ? benchmarkLayerViews(data.value) : []
);
const ladder = computed(() => (data.value ? redeemLadderRows(data.value) : []));
const feeLines = computed(() => (data.value ? feeLedgerLines(data.value) : []));

async function load() {
  if (!props.symbol) return;
  loading.value = true;
  failed.value = false;
  try {
    const res = await getFundDiagnosis(props.symbol);
    data.value = res.data;
  } catch {
    data.value = null;
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

watch(() => props.symbol, load, { immediate: true });
</script>

<template>
  <CardBlock class="diagnosis-section">
    <SectionHeader
      title="基金体检"
      info="只列客观事实与阈值信号：红旗、仓位/集中度/跟踪偏离、赎回费阶梯与持有成本。不评价基金好坏，不构成投资建议。"
      info-label="基金体检口径说明"
    />

    <p v-if="loading" class="diagnosis-section__state" role="status">
      正在读取体检证据卡…
    </p>
    <p v-else-if="failed || !data" class="diagnosis-section__state">
      暂无可展示的体检数据
    </p>

    <template v-else>
      <button
        type="button"
        class="diagnosis-section__toggle"
        :aria-expanded="expanded"
        @click="expanded = !expanded"
      >
        <span class="diagnosis-section__summary">{{ summary?.text }}</span>
        <span class="diagnosis-section__chevron">{{
          expanded ? "收起" : "展开"
        }}</span>
      </button>

      <div v-if="expanded" class="diagnosis-section__body">
        <section class="diagnosis-section__group">
          <h3 class="diagnosis-section__title">红旗信号</h3>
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
              <span
                class="diagnosis-section__level"
                :class="`is-${flag.level}`"
              >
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
          <h3 class="diagnosis-section__title">基准偏离三层</h3>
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
              合同基准原文：{{
                data.benchmark_deviation.benchmark.contract_text
              }}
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
          <h3 class="diagnosis-section__title">持有成本账</h3>
          <p v-if="!data.fee_ledger.available" class="diagnosis-section__empty">
            {{ data.fee_ledger.reason }}
          </p>
          <template v-else>
            <ul v-if="ladder.length" class="diagnosis-section__ladder">
              <li v-for="(row, index) in ladder" :key="index">
                <span>{{ row.condition }}</span>
                <span class="diagnosis-section__ladder-rate">{{
                  row.rate
                }}</span>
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

        <p class="diagnosis-section__disclaimer">{{ data.disclaimer }}</p>
        <ul class="diagnosis-section__caveats">
          <li v-for="(text, index) in data.caveats" :key="index">{{ text }}</li>
        </ul>
      </div>
    </template>
  </CardBlock>
</template>

<style scoped>
.diagnosis-section {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  font-size: var(--text-label);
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

.diagnosis-section__toggle {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: var(--space-2) 0;
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
  background: transparent;
  border: 0;
  border-top: 1px solid var(--border-default);
}

.diagnosis-section__summary {
  font-weight: 600;
}

.diagnosis-section__chevron {
  flex-shrink: 0;
  color: var(--brand-ink);
}

.diagnosis-section__body {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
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
