<!--
  探市「本周值得投」行业投资分面板（中欧财富/qiangungun guide）。

  数据契约见 api/market.ts 的 QiangungunIndustryData 与 /api/market/qiangungun-industry/。
  语义纪律：score 是投资价值分（高=相对更值得投），不是估值温度——
  卡片按分数降序 = 自带排行，label 透出上游七档建议，不套温度档色标。
  数字走字阶令牌（突出但不突兀），来源用中性小字脚注，不构成投资建议。
-->
<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import {
  getQiangungunIndustry,
  type QiangungunIndustryData
} from "@/api/market";
import {
  formatChange,
  formatScore,
  historyText,
  scoreInkVar
} from "./industryScoreMetrics";

defineOptions({ name: "ExploreIndustryScorePanel" });

const loading = ref(false);
const data = ref<QiangungunIndustryData | null>(null);
const failed = ref(false);

const INFO_TEXT =
  "中欧财富行业投资价值分（0-100），分数越高代表相对更值得关注；并非估值温度、情绪恐贪或涨跌预测，" +
  "建议档位以上游口径为准，不构成投资建议。与「行业恐贪」的情绪快照口径不同。";

const FOOT_NOTE =
  "数据来源：中欧财富 qiangungun（仅供参考，非官方合作）。投资分越高代表相对更值得关注，" +
  "并非估值温度或涨跌预测；建议档位与投入比例以上游口径为准，不构成投资建议。" +
  "历史自每日落库起累积。";

const rows = computed(() => data.value?.items || []);
const hasData = computed(() => rows.value.length > 0);
const updatedText = computed(() => data.value?.updated_at || "");

async function fetchData() {
  loading.value = true;
  try {
    const res = await getQiangungunIndustry();
    data.value = res.data;
    failed.value = false;
  } catch (e) {
    console.error("获取行业投资分失败:", e);
    data.value = null;
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

onMounted(fetchData);
</script>

<template>
  <section class="score-panel">
    <SectionHeader
      title="本周值得投"
      :info="INFO_TEXT"
      info-label="本周值得投口径说明"
    >
      <template #action>
        <span v-if="updatedText" class="score-panel__date"
          >{{ updatedText }} 更新</span
        >
      </template>
    </SectionHeader>

    <CardBlock v-if="loading" class="score-panel__state"
      >正在读取行业投资分…</CardBlock
    >
    <CardBlock v-else-if="!hasData" class="score-panel__state">
      <template v-if="failed">行业投资分暂时取不到，请稍后重试</template>
      <template v-else>暂无数据，每日同步后自动展示</template>
    </CardBlock>

    <div v-else class="score-grid">
      <CardBlock v-for="item in rows" :key="item.name" class="score-card">
        <div class="score-card__head">
          <span class="score-card__industry">{{ item.name }}</span>
          <span class="score-card__change">{{
            formatChange(item.change)
          }}</span>
        </div>
        <div
          class="score-card__value"
          :style="{ color: `var(${scoreInkVar(item.advice)})` }"
        >
          {{ formatScore(item.score) }}
        </div>
        <span class="score-card__advice">{{ item.advice }}</span>
        <div v-if="historyText(item.history_days)" class="score-card__meta">
          {{ historyText(item.history_days) }}
        </div>
      </CardBlock>
    </div>

    <p class="score-panel__foot">{{ FOOT_NOTE }}</p>
  </section>
</template>

<style lang="scss" scoped>
/* 深度档内嵌区块：与相邻 ExploreStockBondPanel / MetricDetailTable 统一 24px 区块下边距，
   避免连续区块贴死（外层 ExploreDetailPanel 只管 max-width / padding）。 */
.score-panel {
  margin-bottom: 24px;
}

.score-panel__date {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.score-panel__state {
  padding: 16px;
  color: var(--text-secondary);
}

.score-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 12px;
}

.score-card {
  padding: var(--space-compact);
}

.score-card__head {
  display: flex;
  gap: 6px;
  align-items: baseline;
  justify-content: space-between;
}

.score-card__industry {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.score-card__change {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.score-card__value {
  font-size: var(--text-num-strong, 18px);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.4;
}

.score-card__advice {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.score-card__meta {
  margin-top: 6px;
  font-size: var(--text-label);
  color: var(--text-tertiary, var(--text-secondary));
}

.score-panel__foot {
  margin-top: 12px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}
</style>
