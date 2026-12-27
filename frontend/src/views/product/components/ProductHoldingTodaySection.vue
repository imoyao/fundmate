<!--
  ProductHoldingTodaySection · 重仓股当日表现事实卡（#1356，2026-12-27 用户拍板「口径 A」）。

  ## 只陈述事实，不伪造当日贡献占比
  回答「今天涨的钱主要来自哪些重仓股」：列出前十大重仓股各自的**报告期权重**与
  **当日涨跌幅**（盘中实时，复用自选页同一条前端 JSONP 链路 batchFetchQuotes）。

  ## 为什么不硬算「贡献了今日涨幅的 60%」
  - `fund_holdings` 权重是季报/半年报**滞后快照**，不是今日真实权重；
  - 前十大通常只占 40~60% 仓位，现金/债券/非重仓/QDII 时差都未计入；
  - 用「滞后权重 × 个股当日涨跌」归一化出的占比是近似模型，说成「贡献了今日涨幅
    的 X%」属于伪精确。故本卡**只并排列出权重与当日涨跌两列事实**，让用户自己看，
    并在脚注写明口径，不渲染贡献占比数字。

  ## 与自选页实时性的关系
  当日涨跌幅与自选页同源（腾讯批量 `qt.gtimg.cn`，盘中 30s 轮询同一套解析器），
  不引入分钟级行情——对「哪个重仓股在涨」无增量，只带来封禁风险与口径噪声。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { batchFetchQuotes, type Quote } from "@/utils/realtimeDataSources";
import type { FundHoldingsDetailResult } from "@/api/products";

const props = defineProps<{
  detail: FundHoldingsDetailResult | null;
}>();

const DASH = "—";
const quotes = ref<Map<string, Quote>>(new Map());
const loading = ref(false);

/** 前十大重仓股（按披露顺序，最多 10 只） */
const rows = computed(() => (props.detail?.holdings?.rows ?? []).slice(0, 10));

const basisLabel = computed(() => props.detail?.holdings?.basis_label ?? null);
const reportPeriod = computed(
  () => props.detail?.holdings?.report_period ?? null
);

async function load() {
  const codes = rows.value.map(r => ({
    symbol: r.stock_code,
    type: "stock" as const
  }));
  if (codes.length === 0) {
    quotes.value = new Map();
    return;
  }
  loading.value = true;
  try {
    quotes.value = await batchFetchQuotes(codes);
  } catch {
    quotes.value = new Map();
  } finally {
    loading.value = false;
  }
}

function changePctOf(code: string): number | null {
  const q = quotes.value.get(code);
  return q && Number.isFinite(q.changePct) ? q.changePct : null;
}

function fmtChange(v: number | null): string {
  if (v == null) return DASH;
  const sign = v > 0 ? "+" : "";
  return `${sign}${v.toFixed(2)}%`;
}

function changeClass(v: number | null): string {
  if (v == null || v === 0) return "";
  return v > 0 ? "holding-today__up" : "holding-today__down";
}

watch(
  () => props.detail?.fund_code,
  () => {
    void load();
  },
  { immediate: true }
);
</script>

<template>
  <CardBlock v-if="rows.length" class="holding-today">
    <SectionHeader title="重仓股今日表现" />

    <p v-if="basisLabel" class="holding-today__basis">
      权重口径：{{ basisLabel }}
      <template v-if="reportPeriod"> · 报告期 {{ reportPeriod }}</template>
    </p>

    <div class="holding-today__table-wrap">
      <table
        id="holding-today-table"
        class="detail-table detail-table--fixed holding-today__table"
      >
        <thead>
          <tr>
            <th scope="col" class="detail-table__product">重仓股</th>
            <th scope="col" class="detail-table__num">报告期权重</th>
            <th scope="col" class="detail-table__num">当日涨跌</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="r.stock_code">
            <td class="detail-table__product">
              {{ r.stock_name || r.stock_code }}
            </td>
            <td class="detail-table__num">
              {{ r.ratio != null ? r.ratio.toFixed(2) + "%" : DASH }}
            </td>
            <td
              class="detail-table__num"
              :class="changeClass(changePctOf(r.stock_code))"
            >
              {{ loading ? "…" : fmtChange(changePctOf(r.stock_code)) }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <p class="holding-today__footnote">
      权重为最近报告期披露、当日涨跌为盘中实时行情，二者口径不同：此表仅并列呈现事实，
      不代表当日真实收益贡献，也不构成投资建议。
    </p>
  </CardBlock>
</template>

<style scoped>
.holding-today__basis {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.holding-today__table-wrap {
  overflow-x: auto;
}

.holding-today__up {
  color: var(--color-danger-ink);
}

.holding-today__down {
  color: var(--color-success-ink);
}

.holding-today__footnote {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}
</style>
