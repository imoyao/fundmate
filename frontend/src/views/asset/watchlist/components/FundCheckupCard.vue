<!-- 自选体检事实卡（#3724）：只读展示，不推荐买卖/替换。 -->
<script setup lang="ts">
import { ref } from "vue";
import {
  getFundCheckup,
  type FundCheckupData
} from "@/api/products/fundCheckup";

defineOptions({ name: "FundCheckupCard" });

const expanded = ref(false);
const loading = ref(false);
const failed = ref(false);
const data = ref<FundCheckupData | null>(null);

async function toggle() {
  expanded.value = !expanded.value;
  if (!expanded.value || data.value || loading.value) return;
  loading.value = true;
  failed.value = false;
  try {
    const response = await getFundCheckup();
    data.value = response?.data ?? null;
  } catch {
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

function formatRate(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${value > 0 ? "+" : ""}${(value * 100).toFixed(1)}%`;
}
</script>

<template>
  <section class="checkup">
    <button type="button" class="checkup__toggle" @click="toggle">
      {{ expanded ? "收起自选体检" : "展开自选体检" }}
    </button>
    <p class="checkup__intro">
      只列出可核对的事实与关注标签，由你自主判断，不给出买卖建议。
    </p>
    <template v-if="expanded">
      <p v-if="loading" class="checkup__state">正在读取体检事实…</p>
      <p v-else-if="failed" class="checkup__state">
        体检数据暂时取不到，请稍后重试。
      </p>
      <template v-else-if="data">
        <p class="checkup__coverage">
          已看 {{ data.coverage.requested }} 只 · 有风险指标
          {{ data.coverage.with_metrics }} 只 · 暂无指标
          {{ data.coverage.missing }} 只
        </p>
        <ul v-if="data.items.length" class="checkup__list">
          <li
            v-for="item in data.items.slice(0, 10)"
            :key="item.symbol"
            class="checkup__item"
          >
            <span class="checkup__name">{{
              item.fund_name || item.symbol
            }}</span>
            <span class="checkup__metric"
              >年化 {{ formatRate(item.metrics.annual_return) }}</span
            >
            <span class="checkup__metric"
              >回撤 {{ formatRate(item.metrics.max_drawdown) }}</span
            >
            <span class="checkup__labels">{{
              item.labels.join(" · ") || "暂无关注项"
            }}</span>
          </li>
        </ul>
        <p v-else class="checkup__state">
          还没有可体检的基金。把持仓或自选里的基金补齐后再来看。
        </p>
        <p v-for="note in data.caveats" :key="note" class="checkup__note">
          {{ note }}
        </p>
      </template>
    </template>
  </section>
</template>

<style lang="scss" scoped>
.checkup {
  padding: 10px 0;

  &__toggle {
    padding: 0;
    font: inherit;
    color: var(--brand-ink);
    cursor: pointer;
    background: transparent;
    border: none;

    &:focus-visible {
      outline: none;
      box-shadow: var(--focus-ring);
    }
  }

  &__intro,
  &__coverage,
  &__note,
  &__state {
    margin: 4px 0 0;
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
  }

  &__list {
    padding: 0;
    margin: 8px 0 0;
    list-style: none;
  }

  &__item {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 12px;
    padding: 6px 0;
    font-size: var(--text-small);
    border-top: 1px solid var(--border-light);
  }

  &__name {
    min-width: 160px;
    font-weight: 600;
  }

  &__metric {
    font-variant-numeric: tabular-nums;
  }

  &__labels {
    color: var(--text-secondary);
  }
}
</style>
