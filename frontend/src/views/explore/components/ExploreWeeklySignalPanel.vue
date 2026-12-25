<!--
  探市「本周信号」面板（中欧财富/qiangungun 周度市场观点）。

  数据契约见 api/market.ts 的 QiangungunSignalData 与 /api/market/qiangungun-signal/。
  口径纪律：这是**市场级**周度观点文本（非组合专属、非数值指标）——原先挂在投顾组合
  详情页，等于每个组合都重复渲染同一张与组合无关的卡；2026-12-25 迁到探市深度档，
  与同源的「本周值得投」（行业投资分）、「股债性价比」并列。
  只渲染有值项（标题 / 正文各自 v-if），来源用中性小字脚注，不构成投资建议。
-->
<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { getQiangungunSignal, type QiangungunSignalData } from "@/api/market";
import {
  hasWeeklySignal,
  weeklySignalPeriod,
  weeklySignalView
} from "./weeklySignalMetrics";

defineOptions({ name: "ExploreWeeklySignalPanel" });

const loading = ref(false);
const data = ref<QiangungunSignalData | null>(null);
const failed = ref(false);

const INFO_TEXT =
  "中欧财富周度市场信号：市场级周度观点文本，非某个投顾组合专属、非数值指标；" +
  "与「本周值得投」「股债性价比」同源，周度更新，不构成投资建议。";

const FOOT_NOTE =
  "数据来源：中欧财富（qiangungun，仅供参考，非官方合作）。市场观点仅供参考，" +
  "不构成投资建议；无内容时不展示数据卡。";

const view = computed(() => weeklySignalView(data.value));
const period = computed(() => weeklySignalPeriod(data.value));
const hasData = computed(() => hasWeeklySignal(data.value));

async function fetchData() {
  loading.value = true;
  try {
    const res = await getQiangungunSignal();
    data.value = res.data;
    failed.value = false;
  } catch (e) {
    console.error("获取本周信号失败:", e);
    data.value = null;
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

onMounted(fetchData);
</script>

<template>
  <section class="ws-panel">
    <SectionHeader
      title="本周信号"
      :info="INFO_TEXT"
      info-label="本周信号口径说明"
    >
      <template #action>
        <span v-if="period" class="ws-panel__period">{{ period }}</span>
      </template>
    </SectionHeader>

    <CardBlock v-if="loading" class="ws-panel__state"
      >正在读取本周信号…</CardBlock
    >
    <CardBlock v-else-if="!hasData" class="ws-panel__state">
      <template v-if="failed">本周信号暂时取不到，请稍后重试</template>
      <template v-else>暂无数据，同步后自动展示</template>
    </CardBlock>

    <CardBlock v-else class="ws-card">
      <p v-if="data?.title" class="ws-card__headline">{{ data.title }}</p>
      <p v-if="view" class="ws-card__view">{{ view }}</p>
    </CardBlock>

    <p class="ws-panel__foot">{{ FOOT_NOTE }}</p>
  </section>
</template>

<style lang="scss" scoped>
/* 深度档内嵌区块：与相邻 ExploreIndustryScorePanel / ExploreStockBondPanel 统一
   24px 区块下边距，避免连续区块贴死（外层 ExploreDetailPanel 只管 max-width / padding）。 */
.ws-panel {
  margin-bottom: 24px;
}

.ws-panel__period {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.ws-panel__state {
  padding: 16px;
  color: var(--text-secondary);
}

.ws-card__headline {
  margin: 0 0 8px;
  font-size: var(--text-body);
  font-weight: 600;
  line-height: 1.5;
  color: var(--text-primary);
}

.ws-card__view {
  margin: 0;
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--text-secondary);
}

.ws-panel__foot {
  margin-top: 12px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}
</style>
