<!--
  超额形态诊断（2026-12-30）：回答「超额是细水长流，还是靠少数月份爆发」。
  数据全部来自事实层 excess_shape（本地日频净值与基准序列），前端不换算指标。
-->
<template>
  <ReportMiniBox
    title="超额形态：超额集中在哪几个月"
    sub="月度超额按共同交易日复利后相减；正负按中国市场惯例着色"
    src="来源：本地库日频净值与基准；本报告计算"
    :mini="mini"
  >
    <template v-if="shape?.available">
      <div class="res__stats">
        <div class="res__stat">
          <span class="res__label"
            >最好 {{ shape.top_months || 5 }} 个月贡献</span
          >
          <strong class="res__val">{{ fmt(shape.top5_share_pct) }}%</strong>
        </div>
        <div class="res__stat">
          <span class="res__label">月度超额标准差</span>
          <strong class="res__val"
            >{{ fmt(shape.monthly_excess_std_pct) }}%</strong
          >
        </div>
        <div class="res__stat">
          <span class="res__label">超额最大回撤</span>
          <strong class="res__val"
            >{{ fmt(shape.excess_max_drawdown_pct) }}%</strong
          >
        </div>
        <div class="res__stat">
          <span class="res__label">上行 / 下行捕获</span>
          <strong class="res__val">
            {{ fmt(shape.up_capture_pct) }}% /
            {{ fmt(shape.down_capture_pct) }}%
          </strong>
        </div>
      </div>
      <ReportChart
        :categories="categories"
        :series="chartSeries"
        :height="200"
        zero-line
      />
    </template>
    <p v-else class="res__miss">
      {{ shape?.reason || "月度样本不足，暂无超额形态诊断。" }}
    </p>
  </ReportMiniBox>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { ManagerExcessShape } from "@/api/products/managerEvidence";
import { fmt } from "../composables/useManagerReport";
import ReportChart from "./ReportChart.vue";
import ReportMiniBox from "./ReportMiniBox.vue";

defineOptions({ name: "ReportExcessShape" });

const props = defineProps<{ shape?: ManagerExcessShape }>();

const shape = computed(() => props.shape);
const categories = computed(() =>
  (shape.value?.monthly || []).map(row => row.month)
);
const chartSeries = computed(() => [
  {
    name: "月度超额",
    kind: "bar" as const,
    colorBySign: true,
    data: (shape.value?.monthly || []).map(row => row.excess_pct)
  }
]);
const mini = computed(() => {
  const s = shape.value;
  if (!s?.available) return "样本不足时不给集中度结论。";
  return `${s.sample_months || 0} 个完整月：超额为正 ${s.positive_months || 0} 个月、为负 ${s.negative_months || 0} 个月。${s.basis || ""}`;
});
</script>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.res__stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3, 12px);
  margin-bottom: var(--space-4, 16px);
}

.res__stat {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.res__label {
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.res__val {
  font-size: var(--text-num-strong);
  font-weight: 600;
  color: var(--text-primary);
}

.res__miss {
  margin: 0;
  color: var(--text-tertiary);
}

@include bp.below("md") {
  .res__stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
