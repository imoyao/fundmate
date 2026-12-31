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
          <!-- 2026-12-31 用户反馈：五个灰色数字块「根本看不明白」——分位是
               0–100 的量表，天生该用条形承载。label / 条 / 数值三列，50 分位
               虚线 = 同类中位参考，低于中位的条与数值转告警色。 -->
          <dl class="fund-diagnosis__dims">
            <div
              v-for="item in dimensions"
              :key="item.key"
              class="fund-diagnosis__dim"
              :title="item.basisNote"
            >
              <dt class="fund-diagnosis__dim-label">{{ item.label }}</dt>
              <dd
                class="fund-diagnosis__dim-score"
                :class="{
                  'is-below-median': item.score !== null && item.score < 50
                }"
              >
                <span
                  v-if="item.score !== null"
                  class="fund-diagnosis__dim-track"
                  aria-hidden="true"
                >
                  <span
                    class="fund-diagnosis__dim-fill"
                    :style="{ width: `${item.score}%` }"
                  />
                  <span class="fund-diagnosis__dim-median" />
                </span>
                <span class="fund-diagnosis__dim-value">
                  {{ item.score == null ? "—" : item.score }}
                </span>
              </dd>
            </div>
          </dl>
          <p class="fund-diagnosis__dim-legend" aria-hidden="true">
            <span>0</span>
            <span>50 · 同类中位</span>
            <span>100</span>
          </p>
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
  gap: var(--space-2);
  margin: 0;
}

.fund-diagnosis__dim {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr) 36px;
  gap: var(--space-2);
  align-items: center;
}

.fund-diagnosis__dim-label {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.fund-diagnosis__dim-score {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin: 0;
}

/* 0–100 分位条：轨道为浅底，50 分位虚线做同类中位参考线 */
.fund-diagnosis__dim-track {
  position: relative;
  flex: 1;
  height: 14px;
  overflow: hidden;
  background: var(--bg-subtle);
  border-radius: var(--radius-sm);
}

.fund-diagnosis__dim-fill {
  position: absolute;
  inset: 0 auto 0 0;
  background: var(--brand-500);
  border-radius: var(--radius-sm);
}

/* 低于同类中位的维度：条与数值都转告警色（数值另有位置与长度双重编码，
   不单靠颜色区分） */
.fund-diagnosis__dim-score.is-below-median .fund-diagnosis__dim-fill {
  background: var(--color-warning-fill);
}

.fund-diagnosis__dim-score.is-below-median .fund-diagnosis__dim-value {
  color: var(--color-warning-ink);
}

.fund-diagnosis__dim-median {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 50%;
  width: 0;
  border-left: 1px dashed var(--text-tertiary-ink);
}

.fund-diagnosis__dim-value {
  font-family: var(--font-number, monospace);
  font-size: var(--text-small);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
  text-align: right;
}

/* 刻度说明行：与条形列对齐（label 列 72px + 两倍 gap 让出） */
.fund-diagnosis__dim-legend {
  display: flex;
  justify-content: space-between;
  padding-left: calc(72px + var(--space-2));
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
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
