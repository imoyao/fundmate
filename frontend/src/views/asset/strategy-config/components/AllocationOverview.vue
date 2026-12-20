<!--
  目标配比概览 KPI（看板首屏）：越线标的 / 已设目标 / 目标总和。
  只消费目标配比（跟随作用域）的数据——行为类指标归「行为画像」卡，避免同一数字出现两次。
  加载中 / 失败 / 无持仓一律不渲染：0 会被读成「没有越线」，而实际是「还没取到」。
-->
<template>
  <MetricGrid v-if="visible" class="allocation-overview">
    <MetricCard
      featured
      title="越线标的"
      :value="breachedCount"
      unit="只"
      :caption="breachCaption"
      :value-color="warningColor"
    />
    <MetricCard
      title="已设目标"
      :value="configuredText"
      caption="未设目标的不计越线"
    />
    <MetricCard
      title="目标总和"
      :value="targetSumText"
      unit="%"
      caption="不要求凑满 100"
    />
  </MetricGrid>
</template>

<script setup lang="ts">
import { computed } from "vue";
import MetricCard from "@/components/MetricCard/index.vue";
import MetricGrid from "@/components/MetricGrid/index.vue";
import type { AllocationData } from "@/api/strategyEngine";
import { formatPct } from "./allocationTargetModel";

defineOptions({ name: "AllocationOverview" });

const props = withDefaults(
  defineProps<{
    /** GET /api/strategy/allocation/ 的 data；null = 尚未取到 */
    data?: AllocationData | null;
    /** 切换作用域时旧数据仍在：加载期间不渲染，避免显示上一档的数字 */
    loading?: boolean;
  }>(),
  { data: null, loading: false }
);

const total = computed(() => props.data?.items?.length ?? 0);
const visible = computed(
  () => !props.loading && Boolean(props.data) && total.value > 0
);

const breachedCount = computed(() => props.data?.breached_count ?? 0);
const breachCaption = computed(
  () => `偏离达到阈值 ${formatPct(props.data?.threshold_pct)} 个百分点即越线`
);
const configuredText = computed(
  () => `${props.data?.configured_count ?? 0} / ${total.value}`
);
const targetSumText = computed(() =>
  formatPct(props.data?.target_sum_pct ?? null)
);
/** 越线语义走暖沙金文字级令牌（--color-warning 仅作底/边，禁作前景） */
const warningColor = computed(() =>
  breachedCount.value > 0 ? "var(--color-warning-ink)" : ""
);
</script>
