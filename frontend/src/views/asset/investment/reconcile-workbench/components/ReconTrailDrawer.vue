<template>
  <!--
    就地看 / 修流水的抽屉（2026-12-21 评审稿 §3.2）：份额自洽与分红证据面板
    的「去核对」不再整页跳交易流水页（中断操作链），而是在原地开这个抽屉。
    内部直接复用 ReconInvestmentTrail（全站唯一流水表 TransactionTable +
    行内编辑 / 删除），不新建第二套流水实现，也不需要新增持仓详情 API。
  -->
  <el-drawer
    :model-value="visible"
    :size="drawerSize"
    direction="rtl"
    append-to-body
    :modal="!nestedDialogOpen"
    class="recon-trail-drawer"
    @update:model-value="emit('update:visible', $event)"
  >
    <template #header>
      <div class="recon-trail-drawer__header">
        <h2 class="recon-trail-drawer__title">
          核对流水 · {{ productName || symbol }}
        </h2>
        <p class="recon-trail-drawer__sub">
          看完可直接在这里补录、修改或删除流水
        </p>
      </div>
    </template>
    <ReconInvestmentTrail
      :symbol="symbol"
      :ledger-id="ledgerId"
      :product-name="productName"
      :asset-type="assetType"
      @changed="emit('changed')"
    />
  </el-drawer>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref } from "vue";
import ReconInvestmentTrail from "./ReconInvestmentTrail.vue";
import { provideNestedDialog } from "../composables/useNestedDialog";

defineOptions({ name: "ReconTrailDrawer" });

defineProps<{
  visible: boolean;
  symbol: string;
  ledgerId: number | null;
  productName?: string | null;
  assetType?: string | null;
}>();

const emit = defineEmits<{
  "update:visible": [value: boolean];
  changed: [];
}>();

const nestedDialogOpen = provideNestedDialog();
// 与 ReconQueueDetail 同款：窄屏铺满，宽屏 720px（判据就地，不为一个 ref 抽 composable）
const drawerSize = ref("720px");
const mq = window.matchMedia("(max-width: 720px)");
const onBreakpoint = (e: MediaQueryListEvent) => {
  drawerSize.value = e.matches ? "100%" : "720px";
};
drawerSize.value = mq.matches ? "100%" : "720px";
mq.addEventListener("change", onBreakpoint);
onBeforeUnmount(() => mq.removeEventListener("change", onBreakpoint));
</script>
