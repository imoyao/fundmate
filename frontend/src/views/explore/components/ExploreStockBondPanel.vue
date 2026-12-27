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
import SectionHeader from "@/components/SectionHeader/index.vue";
import {
  getQiangungunStockBond,
  type QiangungunStockBondData
} from "@/api/market";

defineOptions({ name: "ExploreStockBondPanel" });

const loading = ref(false);
const data = ref<QiangungunStockBondData | null>(null);
const failed = ref(false);

const INFO_TEXT =
  "中欧财富周度股债性价比投资分（高=相对更值得配股票），并非估值温度或涨跌预测；" +
  "档位与建议以上游口径为准，周度更新，不构成投资建议。";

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
    <SectionHeader
      title="股债性价比"
      :info="INFO_TEXT"
      info-label="股债性价比口径说明"
    >
      <template #action>
        <span
          v-if="dateText"
          class="sb-panel__date"
          :class="{ 'sb-panel__date--stale': data?.stale }"
        >
          {{ dateText }} 更新<span v-if="data?.stale"> · 数据可能已陈旧</span>
        </span>
      </template>
    </SectionHeader>

    <CardBlock v-if="loading" class="sb-panel__state"
      >正在读取股债性价比打分…</CardBlock
    >
    <CardBlock v-else-if="!hasData" class="sb-panel__state">
      <template v-if="failed">股债打分暂时取不到，请稍后重试</template>
      <template v-else>暂无数据，每日同步后自动展示</template>
    </CardBlock>

    <CardBlock v-else class="sb-card">
      <div class="sb-card__head">
        <span class="sb-card__label">当前投资分</span>
        <span v-if="trendText" class="sb-card__trend">{{ trendText }}</span>
      </div>
      <div class="sb-card__value">{{ scoreText }}</div>
      <span class="sb-card__advice">{{ adviceText }}</span>
      <div v-if="data?.signal_guide" class="sb-card__detail">
        <span class="sb-card__detail-label">信号提示</span
        >{{ data.signal_guide }}
      </div>
      <div v-if="data?.strategy" class="sb-card__detail">
        <span class="sb-card__detail-label">综合策略</span>{{ data.strategy }}
      </div>
    </CardBlock>

    <p class="sb-panel__foot">{{ FOOT_NOTE }}</p>
  </section>
</template>

<style lang="scss" scoped>
/* 深度档内嵌区块：外层 ExploreDetailPanel 已有统一 max-width / padding，
   这里只保留区块下边距（与同档 MetricDetailTable / IndustryPbroeScatter 的 24px 一致），
   避免与本档其它区块贴死。 */
.sb-panel {
  margin-bottom: 24px;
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

/* 卡片内边距交还 CardBlock（--space-standard 24px），与全站卡片基线一致，
   不再手写 16px 18px 的临时值；布局向相邻「本周值得投」看齐：
   标签行 + 分数 + 档位文案 + 规整字段行。 */
.sb-card__head {
  display: flex;
  gap: 6px;
  align-items: baseline;
  justify-content: space-between;
}

.sb-card__label {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.sb-card__trend {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.sb-card__value {
  margin-top: 6px;
  font-size: var(--text-num-strong, 18px);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.4;
}

.sb-card__advice {
  display: block;
  margin-top: 2px;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.sb-card__detail {
  margin-top: 10px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.sb-card__detail-label {
  margin-right: 6px;
  color: var(--text-tertiary-ink);
}

.sb-panel__foot {
  margin-top: 12px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}
</style>
