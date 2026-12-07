<!--
  ClearedCycleLegs · 轮内逐笔

  「这一轮怎么赚的」的最小粒度：建仓 / 加仓 / 减仓 / 清仓四态，卖出笔带该笔已实现
  盈亏（FIFO 配对）。后端在 `_append_sell_leg` 里把 `op` 判好，前端**不按买卖自己推**
  ——「减仓还是清仓」取决于这笔卖完份额是否归零，只有聚合侧知道。

  为什么用竖排列表而不是表格：一段轮次最多几笔到十几笔，表格的列宽会把「价格 ×
  份额 = 金额」这层关系拆散；竖排能一眼读出「2.000 买 3000 份、2.200 卖 3000 份」，
  这正是复盘时要对的东西。宽屏也不改成表格——它嵌在抽屉里，宽度本来就有限。

  `realized_pnl` 为 null 的卖出笔**不隐藏**，而是写明「部分配对，成本不完整」：
  把算不出的那笔藏起来，会让上下两笔的盈亏看起来能加总，其实中间缺了一段。
-->
<template>
  <ol class="cc-legs">
    <li
      v-for="(leg, index) in legs"
      :key="legKey(leg, index)"
      class="cc-legs__item"
    >
      <span class="cc-legs__rail" aria-hidden="true" />
      <span
        class="cc-legs__dot"
        :class="`is-${toneOf(leg)}`"
        aria-hidden="true"
      />

      <div class="cc-legs__body">
        <div class="cc-legs__head">
          <span class="cc-legs__op" :class="`is-${toneOf(leg)}`">
            {{ leg.op }}
          </span>
          <span class="cc-legs__date">{{ leg.date || "--" }}</span>
          <span class="cc-legs__amount">¥{{ formatAmount(leg.amount) }}</span>
        </div>

        <div class="cc-legs__calc">
          <span v-if="leg.price !== null">
            {{ formatPrice(leg.price, leg.asset_type) }} ×
            {{ formatQuantity(leg.shares) }} 份
          </span>
          <span v-else>{{ formatQuantity(leg.shares) }} 份</span>
          <span v-if="leg.fee > 0" class="cc-legs__fee">
            费用 ¥{{ formatAmount(leg.fee) }}
          </span>
        </div>

        <div v-if="leg.txn_type === 'sell'" class="cc-legs__pnl">
          <template v-if="leg.realized_pnl !== null">
            <span class="cc-legs__pnl-label">本笔盈亏</span>
            <MoneyDisplay
              :value="leg.realized_pnl"
              show-sign
              auto-color
              size="sm"
            />
            <RiseFallText
              v-if="leg.pnl_pct !== null"
              :value="leg.pnl_pct"
              size="sm"
            />
          </template>
          <span v-else class="cc-legs__na">
            本笔盈亏 --（部分配对，成本不完整）
          </span>
        </div>
      </div>
    </li>
  </ol>
</template>

<script setup lang="ts">
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import RiseFallText from "@/components/RiseFallText/index.vue";
import { formatAmount } from "@/utils/currency";
import { formatQuantity } from "@/utils/format";
import { formatPrice } from "@/utils/pricePrecision";
import type { ClearedCycleLeg } from "@/api/summary";

defineOptions({ name: "ClearedCycleLegs" });

defineProps<{
  legs: ClearedCycleLeg[];
}>();

/** 流水 id 可能缺失（存量导入），退化成序号兜底，避免 v-for key 撞车 */
const legKey = (leg: ClearedCycleLeg, index: number): string =>
  leg.txn_id !== null ? `t${leg.txn_id}` : `i${index}`;

/**
 * 色调：买 = 中性，卖 = 强调。
 *
 * 刻意**不用红绿**区分买卖：本站红绿是涨跌语义（`--color-rise/fall`），拿它标
 * 「买入/卖出」会让「绿色 = 卖出」被读成「亏了」。减仓与清仓都属卖出，同一色调，
 * 靠文字区分——它们不是两件事，是同一件事的两种程度。
 */
const toneOf = (leg: ClearedCycleLeg): "buy" | "sell" =>
  leg.txn_type === "buy" ? "buy" : "sell";
</script>

<style scoped>
.cc-legs {
  padding: 0;
  margin: 0;
  list-style: none;
}

.cc-legs__item {
  position: relative;
  padding: 0 0 var(--space-3, 12px) 20px;
}

.cc-legs__item:last-child {
  padding-bottom: 0;
}

/* 竖线画在每一项身上、并从圆点下方开始：最后一项没有线，不会拖出一截尾巴 */
.cc-legs__rail {
  position: absolute;
  top: 14px;
  bottom: 0;
  left: 4px;
  width: 1px;
  background: var(--border-default);
}

.cc-legs__item:last-child .cc-legs__rail {
  display: none;
}

.cc-legs__dot {
  position: absolute;
  top: 6px;
  left: 0;
  width: 9px;
  height: 9px;
  background: var(--el-bg-color, #fff);
  border: 2px solid var(--text-tertiary);
  border-radius: 50%;
}

.cc-legs__dot.is-sell {
  border-color: var(--brand-ink);
}

.cc-legs__body {
  min-width: 0;
}

.cc-legs__head {
  display: flex;
  gap: var(--space-2, 8px);
  align-items: baseline;
}

.cc-legs__op {
  flex: none;
  padding: 1px 6px;
  font-size: var(--el-font-size-extra-small, 12px);
  line-height: 18px;
  color: var(--text-secondary);
  background: var(--divider-default);
  border-radius: var(--radius-sm);
}

.cc-legs__op.is-sell {
  color: var(--brand-ink);
  background: var(--brand-100, #fff5f3);
}

.cc-legs__date {
  flex: none;
  font-size: var(--el-font-size-small, 13px);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.cc-legs__amount {
  margin-left: auto;
  font-size: var(--el-font-size-base, 14px);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.cc-legs__calc {
  display: flex;
  gap: var(--space-2, 8px);
  margin-top: 2px;
  font-size: var(--el-font-size-small, 13px);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.cc-legs__fee {
  color: var(--text-tertiary-ink);
}

.cc-legs__pnl {
  display: flex;
  gap: var(--space-2, 8px);
  align-items: baseline;
  margin-top: 4px;
  font-size: var(--el-font-size-small, 13px);
}

.cc-legs__pnl-label {
  color: var(--text-tertiary-ink);
}

.cc-legs__na {
  color: var(--text-tertiary-ink);
}
</style>
