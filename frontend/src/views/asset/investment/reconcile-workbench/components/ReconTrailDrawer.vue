<template>
  <!--
    就地看 / 修流水的抽屉（2026-12-21 评审稿 §3.2）：份额自洽与分红证据面板
    的「去核对」不再整页跳交易流水页（中断操作链），而是在原地开这个抽屉。
    内部直接复用 ReconInvestmentTrail（全站唯一流水表 TransactionTable +
    行内编辑 / 删除），不新建第二套流水实现，也不需要新增持仓详情 API。
  -->
  <AppDrawer
    :model-value="visible"
    :nested-open="nestedDialogOpen"
    class="recon-trail-drawer"
    @update:model-value="emit('update:visible', $event)"
  >
    <template #header>
      <div class="recon-trail-drawer__header">
        <ReconProductDisplay :product="product" />
        <p class="recon-trail-drawer__sub">
          看完可直接在这里补录、修改或删除流水
        </p>
      </div>
    </template>
    <ReconInvestmentTrail
      ref="trailRef"
      :symbol="symbol"
      :ledger-id="ledgerId"
      :product-name="productName"
      :asset-type="assetType"
      @changed="emit('changed')"
    />
    <template #footer>
      <div class="recon-trail-drawer__footer">
        <el-button
          v-if="canAddBuy"
          type="primary"
          plain
          @click="trailRef?.addBuy()"
        >
          补记买入流水
        </el-button>
        <el-button @click="trailRef?.reload()">刷新流水</el-button>
      </div>
    </template>
  </AppDrawer>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import AppDrawer from "@/components/AppDrawer/index.vue";
import ReconProductDisplay from "./ReconProductDisplay.vue";
import ReconInvestmentTrail from "./ReconInvestmentTrail.vue";
import { provideNestedDialog } from "../composables/useNestedDialog";
import { reconProductOf } from "../utils/reconProduct";

defineOptions({ name: "ReconTrailDrawer" });

const props = defineProps<{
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
const product = computed(() => reconProductOf(props.symbol, props.productName));
const canAddBuy = computed(() => Boolean(props.symbol && props.assetType));
const trailRef = ref<{
  reload: () => Promise<void>;
  addBuy: () => void;
} | null>(null);
</script>

<style scoped>
.recon-trail-drawer__header {
  width: 100%;
}

.recon-trail-drawer__sub {
  margin: 4px 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.recon-trail-drawer__footer {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: flex-end;
}
</style>
