<!--
  PositionCostCell · 持仓成本双行（D81）

  **主行** = 持仓成本（移动加权）：剩余成本 ÷ 剩余份额。收益率 / XIRR 的基准。
  **副行** = 券商口径摊薄成本：净投入（含费）÷ 剩余份额。把已实现盈亏摊进成本，
             回答「这仓还差多少回本」，与券商 App 显示的成本一致。

  为什么两行同显而不是二选一：用户在券商 App 看的是摊薄成本，在本系统算收益用的是
  持仓成本，两个数同时存在。只给一个，必然有一边「对不上账」——本次问题的起点就是
  用户手算（摊薄 4.865）与页面（旧口径 5.794）差了 0.93 元却看不出所以然。
  差额恒等于 `已实现盈亏 ÷ 剩余份额`，tooltip 里说明，避免被当成计算错误。

  为什么单独立组件（而不是写在宿主页里）：
  - 持仓表 10 列已吃满 1080/1082 的宽度预算（见宿主页「所属组合」列注释），双行不能
    靠加列解决，只能挤在同一列里；
  - 宿主页受 `check_vue_size` 400 行阈值约束，这段逻辑留在页面里会顶破基线。
-->
<template>
  <div class="cost-cell">
    <MoneyDisplay
      :value="row.avg_price || 0"
      :precision="pricePrecision(row.asset_type)"
      :show-sign="false"
      :auto-color="false"
      size="sm"
    />
    <el-tooltip
      v-if="row.diluted_cost != null"
      :content="DILUTED_COST_TIP"
      placement="top"
    >
      <span class="cost-cell__sub">
        券 {{ formatPrice(row.diluted_cost, row.asset_type) }}
      </span>
    </el-tooltip>
  </div>
</template>

<script setup lang="ts">
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import { formatPrice, pricePrecision } from "@/utils/pricePrecision";
import type { LedgerHoldingRow } from "@/composables/ledger/types";

defineOptions({ name: "PositionCostCell" });

defineProps<{ row: LedgerHoldingRow }>();

/**
 * 副行口径说明。主列与券商 App 的数字不同**不是 bug**，是两个成本概念：
 * 持仓成本是收益率 / XIRR 的基准；摊薄成本把已实现盈亏摊进成本，看回本进度。
 */
const DILUTED_COST_TIP =
  "券商口径：净投入（含手续费）÷ 剩余份额，把已实现盈亏摊进成本，与券商 App 显示的成本一致。与主列之差 = 已实现盈亏 ÷ 剩余份额。";
</script>

<style lang="scss" scoped>
/* 副行必须弱于主行：它是参照口径，不是并列的第二组数字（同一视觉约定见 PnlDualLine，
   见 design.md「Table · 盈亏双线列的视觉层级」）。列宽受 1080/1082 预算约束，
   故副行只放「券 + 价格」，完整口径说明走 tooltip。 */
.cost-cell {
  line-height: 1.2;
  text-align: right;
}

.cost-cell__sub {
  display: block;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  cursor: help;
  opacity: 0.72;
}
</style>
