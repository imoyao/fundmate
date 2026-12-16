<template>
  <!--
    配置重复基金的 1:1 结构化对比抽屉（#3702 一期）。
    只把两只基金的客观指标并排列出来，不出「卖 A 留 B」的强结论：
    同类可直比绝对值，跨类只能比同类分位（债基夏普系统性偏高，直接比会误导）。
  -->
  <el-drawer
    :model-value="modelValue"
    direction="rtl"
    size="min(680px, 92vw)"
    :with-header="false"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="fund-compare">
      <div class="fund-compare__head">
        <h2 class="fund-compare__title">配置重复 · 1:1 对比</h2>
        <el-button text size="small" aria-label="关闭对比" @click="close"
          >关闭</el-button
        >
      </div>

      <p class="fund-compare__pair">
        {{ pair.fund_name_a }} <span class="fund-compare__vs">↔</span>
        {{ pair.fund_name_b }}
      </p>

      <p class="fund-compare__amount">
        <span class="fund-compare__amount-label"
          >重复投入金额 · 处置优先级第一排序键</span
        >
        <span class="fund-compare__amount-value">
          {{ formatAmountCents(pair.overlap_amount_cents) }}
        </span>
      </p>

      <p v-if="loading" class="fund-compare__hint" role="status">
        对比数据加载中…
      </p>
      <div v-else-if="error" class="fund-compare__error" role="alert">
        <span>对比数据暂时取不到，请重试</span>
        <el-button text size="small" @click="load">重试</el-button>
      </div>

      <template v-else-if="data">
        <p class="fund-compare__basis">
          {{
            data.comparison_basis === "absolute"
              ? "同类基金：可直接比较绝对值"
              : "跨基金类型：只比较同类分位，不直接比绝对值"
          }}
        </p>

        <table class="fund-compare__table">
          <caption class="fund-compare__caption">
            {{
              pair.fund_name_a
            }}
            /
            {{
              pair.fund_name_b
            }}
          </caption>
          <thead>
            <tr>
              <th scope="col">指标</th>
              <th scope="col">{{ pair.fund_name_a }}</th>
              <th scope="col">{{ pair.fund_name_b }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in COMPARE_METRIC_ROWS" :key="row.key">
              <th scope="row">{{ row.label }}</th>
              <td>{{ cellValue(0, row) }}</td>
              <td>{{ cellValue(1, row) }}</td>
            </tr>
            <tr>
              <th scope="row">持有年化 XIRR</th>
              <td>{{ formatCompareXirr(data.funds[0]?.xirr) }}</td>
              <td>{{ formatCompareXirr(data.funds[1]?.xirr) }}</td>
            </tr>
          </tbody>
        </table>

        <p class="fund-compare__note">
          仅列客观指标，不构成「卖 A 留
          B」建议。「—」表示口径不一致、样本不足或算不出，不代表数值为 0。
        </p>

        <ul v-if="data.caveats.length" class="fund-compare__caveats">
          <li v-for="(text, index) in data.caveats" :key="index">{{ text }}</li>
        </ul>
      </template>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { watch, ref } from "vue";
import { getFundCompare } from "@/api/holdingOverlap";
import {
  COMPARE_METRIC_ROWS,
  formatAmountCents,
  formatCompareMetric,
  formatComparePercentile,
  formatCompareXirr,
  type FundCompareData,
  type OverlapPair
} from "./holdingOverlapModel";

defineOptions({ name: "FundCompareDrawer" });

const props = defineProps<{
  modelValue: boolean;
  pair: OverlapPair;
  ledgerId?: number;
  portfolioId?: number;
}>();

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
}>();

const data = ref<FundCompareData | null>(null);
const loading = ref(false);
const error = ref(false);

const close = () => emit("update:modelValue", false);

const load = async () => {
  loading.value = true;
  error.value = false;
  data.value = null;
  try {
    const params: {
      fund_code_a: string;
      fund_code_b: string;
      ledger_id?: number;
      portfolio_id?: number;
    } = {
      fund_code_a: props.pair.fund_code_a,
      fund_code_b: props.pair.fund_code_b
    };
    if (props.ledgerId != null) params.ledger_id = props.ledgerId;
    if (props.portfolioId != null) params.portfolio_id = props.portfolioId;
    const res = await getFundCompare(params);
    data.value = res.data;
  } catch (e) {
    console.error("[fund-compare] 对比数据加载失败", e);
    error.value = true;
  } finally {
    loading.value = false;
  }
};

const cellValue = (
  index: number,
  row: (typeof COMPARE_METRIC_ROWS)[number]
): string => {
  const fund = data.value?.funds[index];
  if (!fund) return "—";
  if (data.value?.comparison_basis === "percentile") {
    return formatComparePercentile(fund.peer_percentiles[row.key]);
  }
  return formatCompareMetric(fund.risk?.metrics[row.key], row.percent);
};

watch(
  () => props.modelValue,
  open => {
    if (open) void load();
  }
);
watch(
  () => [props.ledgerId, props.portfolioId],
  () => {
    if (props.modelValue) void load();
  }
);
</script>

<style scoped lang="scss">
.fund-compare {
  padding: var(--space-standard);

  &__head {
    display: flex;
    gap: 8px;
    align-items: center;
    justify-content: space-between;
  }

  &__title {
    margin: 0;
    font-size: var(--text-title);
    color: var(--text-primary);
  }

  &__pair {
    margin: 8px 0 0;
    font-size: var(--text-body);
    color: var(--text-primary);
  }

  &__vs {
    margin: 0 4px;
    color: var(--text-tertiary-ink);
  }

  &__amount {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 10px 12px;
    margin: 12px 0 0;
    background: var(--bg-subtle);
    border-radius: var(--radius-button);
  }

  &__amount-label {
    font-size: var(--text-small);
    color: var(--text-secondary);
  }

  &__amount-value {
    font-size: var(--text-num-strong);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);
  }

  &__hint,
  &__error {
    padding: 12px 0;
    margin: 0;
    font-size: var(--text-small);
    color: var(--text-secondary);
  }

  &__error {
    display: flex;
    gap: 8px;
    align-items: center;
  }

  &__basis {
    margin: 14px 0 8px;
    font-size: var(--text-small);
    color: var(--text-secondary);
  }

  &__table {
    width: 100%;
    border-collapse: collapse;
  }

  &__caption {
    padding-bottom: 6px;
    color: var(--text-tertiary-ink);
    text-align: left;
    caption-side: top;
  }

  &__table th,
  &__table td {
    padding: 8px 6px;
    font-size: var(--text-small);
    text-align: right;
    border-bottom: 1px solid var(--divider-default);
  }

  &__table th:first-child {
    color: var(--text-secondary);
    text-align: left;
  }

  &__table td {
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);
  }

  &__table thead th {
    font-weight: 600;
    color: var(--text-primary);
  }

  &__note {
    margin: 12px 0 0;
    font-size: var(--text-small);
    line-height: 1.6;
    color: var(--text-secondary);
  }

  &__caveats {
    padding-left: 1em;
    margin: 12px 0 0;
    font-size: var(--text-small);
    line-height: 1.6;
    color: var(--text-tertiary-ink);
  }
}
</style>
