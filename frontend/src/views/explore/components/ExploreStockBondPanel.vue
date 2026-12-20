<!--
  探市「股债性价比打分」面板（中欧财富 qiangungun，周度）。

  数据契约见 api/market.ts 的 QiangungunStockBondData 与 /api/market/qiangungun-stockbond/。
  语义纪律：score 是股债性价比投资分（高=相对更值得配股票），不是估值温度——
  不套温度档色标、不做反转，档位文案透出上游口径。

  新鲜度：updated_at 是上游业务日期（非采集时刻），stale=true 时显式提示数据陈旧，
  让「上游停更」可见，而不是被每日采集伪装成「今天刚更新」。
  数字走字阶令牌（突出但不突兀），来源用中性小字脚注，不构成投资建议。
-->
<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import {
  getQiangungunStockBond,
  type QiangungunStockBondData
} from "@/api/market";

defineOptions({ name: "ExploreStockBondPanel" });

const loading = ref(false);
const data = ref<QiangungunStockBondData | null>(null);
const failed = ref(false);

const FOOT_NOTE =
  "数据来源：中欧财富（qiangungun，仅供参考，非官方合作）。股债性价比分越高代表" +
  "相对更值得配置股票类资产，并非估值温度或涨跌预测；档位与建议以上游口径为准，" +
  "周度更新，不构成投资建议。";

const hasData = computed(
  () => data.value?.score !== null && data.value?.score !== undefined
);
const scoreText = computed(() => {
  const s = data.value?.score;
  return s !== null && s !== undefined && Number.isFinite(s)
    ? s.toFixed(0)
    : "—";
});
const trendText = computed(() => {
  const t = data.value?.trend;
  if (t === "UP") return "↑ 较上期上行";
  if (t === "DOWN") return "↓ 较上期回落";
  return "";
});
const adviceText = computed(
  () => data.value?.advice || data.value?.level || ""
);
const dateText = computed(() => data.value?.updated_at || "");

async function fetchData() {
  loading.value = true;
  try {
    const res = await getQiangungunStockBond();
    data.value = res.data;
    failed.value = false;
  } catch (e) {
    console.error("获取股债性价比打分失败:", e);
    data.value = null;
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

onMounted(fetchData);
</script>

<template>
  <section class="sb-panel">
    <div class="sb-panel__head">
      <h2 class="sb-panel__title">股债性价比</h2>
      <span
        v-if="dateText"
        class="sb-panel__date"
        :class="{ 'sb-panel__date--stale': data?.stale }"
      >
        {{ dateText }} 更新<span v-if="data?.stale"> · 数据可能已陈旧</span>
      </span>
    </div>

    <CardBlock v-if="loading" class="sb-panel__state"
      >正在读取股债性价比打分…</CardBlock
    >
    <CardBlock v-else-if="!hasData" class="sb-panel__state">
      <template v-if="failed">股债打分暂时取不到，请稍后重试</template>
      <template v-else>暂无数据，每日同步后自动展示</template>
    </CardBlock>

    <CardBlock v-else class="sb-card">
      <div class="sb-card__main">
        <div class="sb-card__score">{{ scoreText }}</div>
        <div class="sb-card__meta">
          <span class="sb-card__level">{{ adviceText }}</span>
          <span v-if="trendText" class="sb-card__trend">{{ trendText }}</span>
        </div>
      </div>
      <p v-if="data?.signal_guide" class="sb-card__signal">
        {{ data.signal_guide }}
      </p>
      <p v-if="data?.strategy" class="sb-card__strategy">
        综合策略：{{ data.strategy }}
      </p>
    </CardBlock>

    <p class="sb-panel__foot">{{ FOOT_NOTE }}</p>
  </section>
</template>

<style lang="scss" scoped>
.sb-panel__head {
  display: flex;
  gap: 10px;
  align-items: baseline;
  margin-bottom: 12px;
}

.sb-panel__title {
  font-size: var(--text-title);
  font-weight: 600;
}

.sb-panel__date {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.sb-panel__date--stale {
  color: var(--color-warning, #d48806);
}

.sb-panel__state {
  padding: 16px;
  color: var(--text-secondary);
}

.sb-card {
  padding: 16px 18px;
}

.sb-card__main {
  display: flex;
  gap: 16px;
  align-items: baseline;
}

.sb-card__score {
  font-size: var(--text-num-hero, 24px);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
}

.sb-card__meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 14px;
  font-size: var(--text-small);
}

.sb-card__level {
  color: var(--text-primary);
}

.sb-card__trend {
  color: var(--text-secondary);
}

.sb-card__signal,
.sb-card__strategy {
  margin-top: 10px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.sb-panel__foot {
  margin-top: 12px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}
</style>
