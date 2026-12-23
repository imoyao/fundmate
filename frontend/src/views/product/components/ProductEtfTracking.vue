<script setup lang="ts">
import { computed, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { fetchEtfTracking, type EtfTrackingResult } from "@/api/products";
import {
  feederView,
  premiumView,
  trackingInfo,
  trackingView
} from "./indexSignalsModel";

/**
 * 详情页「ETF 跟踪偏离」子区块（#1944 第 2 项）：三层拆解 + 折溢价率。
 *
 * ## 三层可加（口径核心，勿改）
 *
 *     场内价偏离 = 费率拖累 + 残差 + 折溢价扰动
 *     净值偏离   = 费率拖累 + 残差
 *
 * - **场内价偏离** = ETF 场内价区间收益 − 指数区间收益；
 * - **净值偏离** = ETF 净值区间收益 − 指数区间收益（净值已扣管理费/托管费）；
 * - **费率拖累** = −年化运作费率 × 区间年数；
 * - **残差** = 净值偏离 − 费率拖累（现金留存 / 调仓摩擦 / 分红税 / 口径差）；
 * - **折溢价扰动** = 场内价偏离 − 净值偏离（不是跟踪误差）。
 *
 * ## 降级
 *
 * - 无「指数↔ETF」关联记录（覆盖率约 66.4%）→ 整块 `available=false` + 原因；
 * - 共同交易日 < 60 天 → 整块不可用（三个月样本的年化拖累是伪精度）；
 * - 费率缺项 → 费率拖累与残差 `null`（显示「—」），**不补 0**；
 * - 口径与 caveats 进区块标题的问号（`SectionHeader` 的 `info`），不铺页面正文。
 *
 * 本组件挂在 ETF 详情页的行情区块下（`ProductStockSection` 之后），
 * 与 `ProductStockSection` 同品类门控。
 */
const props = defineProps<{
  /** ETF 代码（裸 6 位码） */
  symbol: string;
}>();

const loading = ref(false);
const failed = ref(false);
const data = ref<EtfTrackingResult | null>(null);

const tracking = computed(() => (data.value ? trackingView(data.value) : null));
const premium = computed(() => (data.value ? premiumView(data.value) : null));
const feeder = computed(() => (data.value ? feederView(data.value) : null));
const info = computed(() => trackingInfo(data.value));

async function load() {
  if (!props.symbol) return;
  loading.value = true;
  failed.value = false;
  data.value = null;
  try {
    const res = await fetchEtfTracking(props.symbol);
    data.value = res.data;
  } catch {
    // 接口失败：整块降级，不阻塞 ETF 详情页其余区块
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

watch(() => props.symbol, load, { immediate: true });
</script>

<template>
  <CardBlock class="etf-track">
    <SectionHeader
      title="跟踪偏离"
      :info="info || undefined"
      info-label="跟踪偏离口径说明"
    />

    <p v-if="loading" class="etf-track__hint">正在计算跟踪偏离…</p>

    <p v-else-if="failed || !data" class="etf-track__hint">
      暂无可展示的跟踪偏离
    </p>

    <template v-else>
      <p v-if="tracking && !tracking.available" class="etf-track__hint">
        {{ tracking.reason }}
      </p>

      <template v-else-if="tracking">
        <dl class="etf-track__rows">
          <div
            v-for="row in tracking.rows"
            :key="row.key"
            class="etf-track__row"
          >
            <dt class="etf-track__label">{{ row.label }}</dt>
            <dd class="etf-track__value">{{ row.value }}</dd>
          </div>
        </dl>
        <p v-if="tracking.spanText" class="etf-track__meta">
          {{ tracking.spanText }}
        </p>
      </template>

      <dl class="facts-grid">
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">折溢价率</dt>
          <dd class="facts-grid__value">{{ premium?.valueText ?? "—" }}</dd>
        </div>
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">联接层费率差</dt>
          <dd class="facts-grid__value">{{ feeder?.gapText ?? "—" }}</dd>
        </div>
      </dl>
      <p v-if="premium && !premium.available" class="etf-track__hint">
        {{ premium.reason }}
      </p>
      <p v-if="feeder && !feeder.available" class="etf-track__hint">
        {{ feeder.reason }}
      </p>
      <p v-else-if="feeder?.metaText" class="etf-track__meta">
        {{ feeder.metaText }}
      </p>

      <p class="section-footnote section-footnote--spaced">
        {{ data.disclaimer }}
      </p>
    </template>
  </CardBlock>
</template>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.etf-track {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.etf-track__hint,
.etf-track__meta {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.etf-track__rows {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 0;
  margin: 0;
}

.etf-track__row {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
  min-height: 36px;
  padding: 0 var(--space-2);
  border-top: 1px solid var(--border-subtle);
}

.etf-track__row:first-child {
  border-top: none;
}

.etf-track__label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.etf-track__value {
  margin: 0;
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

@include bp.above("sm") {
  .etf-track__rows {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    column-gap: var(--space-compact);
  }
}
</style>
