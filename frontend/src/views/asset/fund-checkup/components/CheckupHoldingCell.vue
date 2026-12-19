<!--
  体检表持仓单元格：金额 + 比例两行（MoneyWithRatio），与自选页同形。
  原先市值 / 盈亏 / 收益率 / 天数 / 账户五件东西挤在一列（用户反馈「挤在一堆」），
  现按自选页口径拆成两列：
  - kind="marketValue"：持仓市值 + 占投资类总市值比例（权重，不是涨跌 →
    不带正负号、中性色）；
  - kind="pnl"：持仓浮盈亏 + 收益率（真盈亏 → 带符号、默认涨跌色）。
  天数与账户已移到基金列下方作辅文案（CheckupTable），不再混进金额列。
-->
<script setup lang="ts">
import MoneyWithRatio from "@/components/MoneyWithRatio/index.vue";
import type { FundCheckupHolding } from "@/api/products/fundCheckup";
import { DASH } from "../checkupModel";

defineOptions({ name: "CheckupHoldingCell" });

defineProps<{
  holding: FundCheckupHolding | null;
  kind: "marketValue" | "pnl";
}>();
</script>

<template>
  <div class="holding-cell">
    <template v-if="holding">
      <MoneyWithRatio
        v-if="kind === 'marketValue'"
        :value="holding.market_value"
        :ratio="holding.weight_pct"
        :show-sign="false"
        :show-currency="true"
        :auto-color="false"
        :show-ratio-sign="false"
        :ratio-auto-color="false"
        money-size="sm"
      />
      <MoneyWithRatio
        v-else
        :value="holding.pnl"
        :ratio="holding.pnl_percent"
        :show-currency="false"
        money-size="sm"
      />
    </template>
    <span v-else-if="kind === 'marketValue'" class="holding-cell__watch-only">
      仅自选
    </span>
    <span v-else class="holding-cell__watch-only">{{ DASH }}</span>
  </div>
</template>

<style scoped>
.holding-cell {
  display: inline-block;
  text-align: right;
}

.holding-cell__watch-only {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
