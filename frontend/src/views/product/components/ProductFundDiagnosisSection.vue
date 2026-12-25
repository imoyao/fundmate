<script setup lang="ts">
import { computed, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import CompareToggle from "@/components/CompareToggle/index.vue";
import type {
  FundPerformanceResult,
  ProductResolveResult
} from "@/api/products";
import FundRadarChart from "./FundRadarChart.vue";
import ProductAlertButton from "./ProductAlertButton.vue";
import { fetchFundPerformance } from "./productProfileCache";
import {
  FUND_RADAR_INFO,
  fundDiagnosisConclusion,
  fundRadarDimensions,
  radarReady
} from "./fundDiagnosisModel";

/**
 * 详情页「基金诊断」区块（#1968）。
 *
 * 用 `fund-performance` 的同类内分位拼出五个维度（收益能力 / 抗风险 / 性价比 /
 * 持有胜率 / 稳定性），给雷达 + 一句话结论，并把「加入对比 / 设提醒」挂在卡内。
 * 缺分位如实显示「—」，样本少时不画雷达、不下结论；不输出评分之外的买卖建议。
 */
const props = defineProps<{
  product: ProductResolveResult;
}>();

const loading = ref(false);
const failed = ref(false);
const perf = ref<FundPerformanceResult | null>(null);

const dimensions = computed(() => fundRadarDimensions(perf.value));
const hasAny = computed(() =>
  dimensions.value.some(item => item.score !== null)
);
const canDrawRadar = computed(() => radarReady(dimensions.value));
const conclusion = computed(() =>
  fundDiagnosisConclusion(perf.value, dimensions.value)
);

async function load() {
  if (!props.product.symbol) return;
  loading.value = true;
  failed.value = false;
  try {
    perf.value = await fetchFundPerformance(props.product.symbol);
  } catch {
    perf.value = null;
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

watch(() => props.product.symbol, load, { immediate: true });
</script>

<template>
  <CardBlock class="fund-diagnosis">
    <SectionHeader
      title="基金诊断"
      :info="FUND_RADAR_INFO"
      info-label="基金诊断口径说明"
    >
      <template #badge>
        <span class="fund-diagnosis__badge">客观参考</span>
      </template>
    </SectionHeader>

    <p v-if="loading" class="fund-diagnosis__state" role="status">
      正在读取同类分位…
    </p>

    <p
      v-else-if="failed || !perf || !perf.applicable"
      class="fund-diagnosis__state"
    >
      暂无可展示的基金诊断数据
    </p>

    <p v-else-if="!hasAny" class="fund-diagnosis__state">
      同类样本不足，暂不生成五维分位
    </p>

    <template v-else>
      <div class="fund-diagnosis__main">
        <div class="fund-diagnosis__chart">
          <FundRadarChart v-if="canDrawRadar" :dimensions="dimensions" />
          <p v-else class="fund-diagnosis__chart-hint">
            部分维度同类样本不足，暂不绘制雷达图
          </p>
        </div>
        <div class="fund-diagnosis__side">
          <p class="fund-diagnosis__conclusion">{{ conclusion }}</p>
          <dl class="fund-diagnosis__dims">
            <div
              v-for="item in dimensions"
              :key="item.key"
              class="fund-diagnosis__dim"
              :title="item.basisNote"
            >
              <dt class="fund-diagnosis__dim-label">{{ item.label }}</dt>
              <dd class="fund-diagnosis__dim-score">
                {{ item.score == null ? "—" : item.score }}
              </dd>
            </div>
          </dl>
        </div>
      </div>

      <div class="fund-diagnosis__actions">
        <span class="fund-diagnosis__actions-label">继续看</span>
        <CompareToggle kind="fund" :symbol="product.symbol" />
        <ProductAlertButton
          :symbol="product.symbol"
          :market="product.market"
          :venue="product.venue"
          :asset-type="product.asset_type"
          :display-name="product.display_name"
        />
      </div>

      <p class="fund-diagnosis__footnote">
        口径：基于公开净值与同类内分位，仅供参考，不构成投资建议。
      </p>
    </template>
  </CardBlock>
</template>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.fund-diagnosis {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.fund-diagnosis__badge {
  flex-shrink: 0;
  padding: 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

.fund-diagnosis__state {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.fund-diagnosis__main {
  display: flex;
  gap: var(--space-5);
  align-items: center;
}

.fund-diagnosis__chart {
  flex: 0 0 260px;
  min-width: 0;
}

.fund-diagnosis__chart-hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.fund-diagnosis__side {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
}

.fund-diagnosis__conclusion {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 500;
  line-height: 1.6;
  color: var(--text-primary);
}

.fund-diagnosis__dims {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(112px, 1fr));
  gap: var(--space-2) var(--space-3);
  margin: 0;
}

.fund-diagnosis__dim {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
  padding: 4px var(--space-2);
  background: var(--bg-subtle);
  border-radius: var(--radius-sm);
}

.fund-diagnosis__dim-label {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.fund-diagnosis__dim-score {
  margin: 0;
  font-family: var(--font-number, monospace);
  font-size: var(--text-small);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.fund-diagnosis__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  padding-top: var(--space-3);
  border-top: 1px solid var(--border-light);
}

.fund-diagnosis__actions-label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.fund-diagnosis__footnote {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

@include bp.below("md") {
  .fund-diagnosis__main {
    flex-direction: column;
    align-items: stretch;
  }

  .fund-diagnosis__chart {
    flex: none;
  }
}
</style>
