<!--
  投顾组合详情「本周信号」卡（蛋卷/qiangungun latestSignal）。

  市场级周度观点文本（非组合专属、非数值指标），作为陪伴内容补充——
  与收益/风险数值块不重复（遵守详情页「指标唯一归属」纪律）。
  只渲染有值项；观点属辅助参考，不构成投资建议；无数据整卡不渲染。
-->
<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import { getQiangungunSignal, type QiangungunSignalData } from "@/api/market";

defineOptions({ name: "AdvisorWeeklySignal" });

const data = ref<QiangungunSignalData | null>(null);

const view = computed(
  () => data.value?.synthesize_view || data.value?.abstract || ""
);
const period = computed(() => {
  const d = data.value;
  if (!d) return "";
  return d.departure_date && d.end_date
    ? `${d.departure_date} — ${d.end_date}`
    : "";
});

async function fetchData() {
  try {
    const res = await getQiangungunSignal();
    data.value = res.data;
  } catch (e) {
    console.error("获取本周信号失败:", e);
    data.value = null;
  }
}

onMounted(fetchData);
</script>

<template>
  <CardBlock
    v-if="data && (data.title || view)"
    id="nav-advisor-signal"
    class="weekly-signal"
  >
    <div class="weekly-signal__head">
      <h2 class="weekly-signal__title">本周信号</h2>
      <span v-if="period" class="weekly-signal__period">{{ period }}</span>
    </div>
    <p v-if="data.title" class="weekly-signal__headline">{{ data.title }}</p>
    <p v-if="view" class="weekly-signal__view">{{ view }}</p>
    <p class="weekly-signal__foot">市场观点仅供参考，不构成投资建议。</p>
  </CardBlock>
</template>

<style lang="scss" scoped>
.weekly-signal {
  padding: 16px 18px;
}

.weekly-signal__head {
  display: flex;
  gap: 10px;
  align-items: baseline;
  margin-bottom: 8px;
}

.weekly-signal__title {
  font-size: var(--text-lg, 16px);
  font-weight: 600;
}

.weekly-signal__period {
  font-size: var(--text-xs, 12px);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.weekly-signal__headline {
  margin: 0 0 8px;
  font-size: var(--text-base, 14px);
  font-weight: 600;
  line-height: 1.5;
  color: var(--text-primary);
}

.weekly-signal__view {
  margin: 0;
  font-size: var(--text-sm, 13px);
  line-height: 1.7;
  color: var(--text-secondary);
}

.weekly-signal__foot {
  margin: 10px 0 0;
  font-size: var(--text-xs, 12px);
  color: var(--text-tertiary-ink);
}
</style>
