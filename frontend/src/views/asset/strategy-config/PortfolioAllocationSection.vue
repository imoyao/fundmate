<!--
  组合详情页「配置目标」区块（2026-11-30）。

  为什么复用「策略配置」页的目标配比卡
      目标配比就是这一页的**投资政策**：组合是问责单元，问责需要一条自己定的线。
      卡片的编辑态（整体覆盖语义、留空 ≠ 0%、目标总和提示）在两边必须完全一致，
      抄一份到组合详情只会让两处慢慢漂移。

  与策略配置页的差别
      这里作用域固定为本组合（`portfolioId`），没有切换器——用户已经在组合里了，
      再让他选一次作用域只会产生「我在养老组合，为什么看到全家的目标」这种疑问。
-->
<template>
  <AllocationTargetCard
    :data="allocation"
    :loading="allocationLoading"
    :error="allocationError"
    :saving="allocationSaving"
    :reminder-refreshing="reminderRefreshing"
    @save="saveTargets"
    @refresh-reminders="refreshReminders"
    @retry="loadAllocation"
  />
</template>

<script setup lang="ts">
import { computed, onMounted } from "vue";
import AllocationTargetCard from "./components/AllocationTargetCard.vue";
import { useAllocationTargets } from "./useStrategyConfig";

defineOptions({ name: "PortfolioAllocationSection" });

const props = defineProps<{
  /** 组合级口径；本区块只服务组合详情，故必填且不提供家庭档 */
  portfolioId: number;
}>();

const scope = computed<number | null>(() => props.portfolioId);

const {
  allocation,
  allocationLoading,
  allocationError,
  allocationSaving,
  reminderRefreshing,
  loadAllocation,
  saveTargets,
  refreshReminders
} = useAllocationTargets(scope);

onMounted(() => {
  void loadAllocation();
});
</script>
