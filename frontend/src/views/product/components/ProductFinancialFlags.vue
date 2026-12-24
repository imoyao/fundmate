<script setup lang="ts">
import { computed, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { getStockFinancials, type StockFinancialItem } from "@/api/products";
import {
  METRIC_KEYS,
  flagsUsable,
  levelClass,
  metricText,
  summarySegments
} from "./financialFlagsModel";

/**
 * 详情页「财报红旗」子区块（#1946）：上市公司财务事实异常 + 关键指标。
 *
 * ## 口径（改之前先读）
 *
 * - **只给事实与阈值**：六类红旗（经营现金流连续为负 / 净现比背离 / 扣非亏损 /
 *   商誉占净资产过高 / 应收存货增速超营收 / 非标审计意见）+ 关键指标子集；
 *   不做 0~100 分、不出 A~D 档、不推导买卖（D112「客观参考，非投资建议」）。
 * - **缺数记「数据不足」**：银行 / 保险没有存货与毛利率字段，对应项记 unknown，
 *   不按 0 处理；缺数渲染「—」不补 0。
 * - **口径与 caveats 进问号**（`BasisTip`），不铺页面正文。
 * - 数据源：东财 datacenter 公开三表，**按需抓 + TTL 缓存 + 不落库**；
 *   只问当前这只票（用户触达范围之内），不做全市场扫描。
 *
 * 本组件挂在场内行情区之后（仅 stock 品类渲染）。
 */
const props = defineProps<{
  /** 股票代码（裸 6 位或带前缀，后端归一） */
  symbol: string;
}>();

const DASH = "—";

const loading = ref(false);
const failed = ref(false);
const item = ref<StockFinancialItem | null>(null);

const usable = computed(() => flagsUsable(item.value));
const segments = computed(() => summarySegments(item.value));
const metrics = computed(() =>
  METRIC_KEYS.map(key => item.value?.flags.key_metrics?.[key]).filter(
    (m): m is NonNullable<typeof m> => !!m
  )
);

/** 口径说明：全部进问号（不铺正文） */
const info = computed(() => {
  const flags = item.value?.flags;
  if (!flags) return "";
  return [flags.reason ?? "", ...(flags.caveats ?? [])]
    .filter(Boolean)
    .join(" ");
});

async function load() {
  if (!props.symbol) return;
  loading.value = true;
  failed.value = false;
  item.value = null;
  try {
    const res = await getStockFinancials({ codes: props.symbol });
    item.value = res.data?.items?.[0] ?? null;
  } catch {
    // 接口失败：整块降级，不阻塞详情的其余区块
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

watch(() => props.symbol, load, { immediate: true });
</script>

<template>
  <CardBlock class="fin-flags">
    <SectionHeader
      title="财报红旗"
      :info="info || undefined"
      info-label="财报红旗口径说明"
    />

    <p v-if="loading" class="fin-flags__hint">正在读取财报数据…</p>

    <p v-else-if="failed || !item" class="fin-flags__hint">
      暂无可展示的财报数据
    </p>

    <p v-else-if="!usable" class="fin-flags__hint">
      {{ item.reason ?? item.flags?.reason ?? "该标的暂无财务披露数据" }}
    </p>

    <template v-else>
      <p class="fin-flags__meta">
        最新报告期 {{ item.latest_report_name ?? DASH }}（{{
          item.as_of ?? DASH
        }}）
      </p>

      <dl class="fin-flags__summary">
        <div
          v-for="seg in segments"
          :key="seg.level"
          class="fin-flags__summary-item"
        >
          <dt class="fin-flags__summary-label">{{ seg.label }}</dt>
          <dd class="fin-flags__summary-count" :class="levelClass(seg.level)">
            {{ seg.count }}
          </dd>
        </div>
      </dl>

      <ul class="fin-flags__list">
        <li
          v-for="flag in item.flags.items"
          :key="flag.key"
          class="fin-flags__row"
        >
          <span class="fin-flags__level" :class="levelClass(flag.level)">
            {{ flag.level_label }}
          </span>
          <span class="fin-flags__body">
            <span class="fin-flags__row-head">
              <span class="fin-flags__name">{{ flag.title }}</span>
              <span class="fin-flags__value" :class="levelClass(flag.level)">
                {{ flag.value_text ?? DASH }}
              </span>
            </span>
            <span v-if="flag.threshold_text" class="fin-flags__meta">
              阈值 {{ flag.threshold_text }}
              <template v-if="flag.detail"> · {{ flag.detail }}</template>
            </span>
            <span v-if="flag.reason" class="fin-flags__meta">
              {{ flag.reason }}
            </span>
          </span>
        </li>
      </ul>

      <dl class="facts-grid">
        <div
          v-for="metric in metrics"
          :key="metric.key"
          class="facts-grid__cell"
        >
          <dt class="facts-grid__label">{{ metric.label }}</dt>
          <dd class="facts-grid__value">{{ metricText(metric) }}</dd>
        </div>
      </dl>

      <p class="section-footnote section-footnote--spaced">
        {{ item.disclaimer }}
      </p>
    </template>
  </CardBlock>
</template>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.fin-flags {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.fin-flags__hint,
.fin-flags__meta {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.fin-flags__summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-2);
  margin: 0;
}

.fin-flags__summary-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.fin-flags__summary-label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.fin-flags__summary-count {
  margin: 0;
  font-size: var(--text-num-strong);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.fin-flags__summary-count.is-alert,
.fin-flags__level.is-alert,
.fin-flags__value.is-alert {
  color: var(--color-danger-ink);
}

.fin-flags__summary-count.is-watch,
.fin-flags__level.is-watch,
.fin-flags__value.is-watch {
  color: var(--color-warning-ink);
}

.fin-flags__summary-count.is-unknown,
.fin-flags__level.is-unknown {
  color: var(--text-tertiary-ink);
}

.fin-flags__list {
  display: flex;
  flex-direction: column;
  gap: 0;
  padding: 0;
  margin: 0;
  list-style: none;
}

.fin-flags__row {
  display: flex;
  gap: var(--space-2);
  align-items: flex-start;
  padding: var(--space-1) 0;
  border-top: 1px solid var(--border-subtle);
}

.fin-flags__row:first-child {
  border-top: none;
}

.fin-flags__level {
  flex: none;
  min-width: 56px;
  font-size: var(--text-label);
  font-weight: 600;
}

.fin-flags__body {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.fin-flags__row-head {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
}

.fin-flags__name {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.fin-flags__value {
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

@include bp.above("sm") {
  .fin-flags__summary {
    grid-template-columns: repeat(4, minmax(0, 1fr));
    column-gap: var(--space-compact);
  }
}
</style>
