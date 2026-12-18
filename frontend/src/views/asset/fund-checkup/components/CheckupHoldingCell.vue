<!-- 体检表「持仓」列：市值 / 浮盈亏与收益率 / 持有天数与账户；仅自选显示状态占位。 -->
<script setup lang="ts">
import { computed } from "vue";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import RiseFallText from "@/components/RiseFallText/index.vue";
import type { FundCheckupHolding } from "@/api/products/fundCheckup";
import { holdingCaption } from "../checkupModel";

defineOptions({ name: "CheckupHoldingCell" });

const props = defineProps<{
  holding: FundCheckupHolding | null;
}>();

const caption = computed(() => holdingCaption(props.holding));
const accountsTitle = computed(() =>
  props.holding?.accounts.length ? props.holding.accounts.join("、") : undefined
);
</script>

<template>
  <div v-if="holding" class="holding-cell">
    <MoneyDisplay
      :value="holding.market_value"
      :show-sign="false"
      :auto-color="false"
      size="sm"
    />
    <div class="holding-cell__pnl">
      <MoneyDisplay :value="holding.pnl" size="sm" />
      <RiseFallText
        v-if="holding.pnl_percent !== null"
        :value="holding.pnl_percent"
        size="sm"
        :precision="2"
      />
    </div>
    <span v-if="caption" class="holding-cell__meta" :title="accountsTitle">
      {{ caption }}
    </span>
  </div>
  <span v-else class="holding-cell__watch-only">仅自选</span>
</template>

<style scoped>
.holding-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  align-items: flex-end;
  line-height: 1.3;
}

.holding-cell__pnl {
  display: inline-flex;
  gap: 4px;
  align-items: baseline;
  font-variant-numeric: tabular-nums;
}

.holding-cell__meta {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.holding-cell__watch-only {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
