<script setup lang="ts">
import { computed } from "vue";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import { formatDate } from "@/utils/date";
import type { WatchlistItem } from "@/api/watchlist";

/**
 * 「持有」区块（#1285 → v2）：先给两个 18/600 的 KPI（赚多少 / 值多少），
 * 成本价与份额等明细降为 14/500 的两列键值。
 *
 * `.wqv-cell` 只作为既有 e2e 的定位钩子保留，四格文案与数值不变：
 * 持仓收益 / 持仓市值进 KPI，成本价 / 持有数量留在明细。
 */
const props = defineProps<{
  item: WatchlistItem | null;
  precision: number;
}>();

/**
 * 数量带千分位：原实现直接插原始值（`82863.18`），与持仓明细抽屉的
 * `16,000` 两种写法并存。份额是会被逐位核对的数据，位数必须一眼可数。
 */
function quantityText(value: number | null | undefined): string {
  return value == null ? "—" : Number(value).toLocaleString();
}

const rateText = computed(() => {
  const rate = props.item?.holding_pnl_percent;
  if (rate == null) return "";
  return `${rate > 0 ? "+" : ""}${rate.toFixed(2)}%`;
});
</script>

<template>
  <DrawerSection title="持有">
    <dl class="pd-kpis">
      <div v-if="item?.holding_pnl != null" class="pd-kpi wqv-cell">
        <dt class="pd-kpi__label">持仓收益</dt>
        <dd class="pd-kpi__value">
          <MoneyDisplay :value="item.holding_pnl" size="sm" />
        </dd>
        <dd v-if="rateText" class="pd-kpi__sub">收益率 {{ rateText }}</dd>
      </div>
      <div v-if="item?.position_market_value != null" class="pd-kpi wqv-cell">
        <dt class="pd-kpi__label">持仓市值</dt>
        <dd class="pd-kpi__value">
          <MoneyDisplay
            :value="item.position_market_value"
            size="sm"
            :show-sign="false"
            :auto-color="false"
          />
        </dd>
        <dd class="pd-kpi__sub">
          份额 {{ quantityText(item?.holding_quantity) }}
        </dd>
      </div>
    </dl>

    <div class="pd-partition">
      <span class="pd-partition__title">持仓成本</span>
      <dl class="pd-facts">
        <div class="pd-fact wqv-cell">
          <dt class="pd-fact__label">成本价</dt>
          <dd class="pd-fact__value">
            <MoneyDisplay
              v-if="item?.holding_cost_price != null"
              :value="item.holding_cost_price"
              :precision="precision"
              size="sm"
              :show-sign="false"
              :auto-color="false"
            />
            <span v-else>—</span>
          </dd>
        </div>
        <div class="pd-fact wqv-cell">
          <dt class="pd-fact__label">持有数量</dt>
          <dd class="pd-fact__value">
            {{ quantityText(item?.holding_quantity) }}
          </dd>
        </div>
        <!-- 「添加日」语义模糊（是添加自选日还是首次购买日？用户 2026-12-21 反馈）：
             这就是自选记录的创建日 `created_at`，改称「添加自选日」与表格列名同词。
             同时，备注区末行的「已添加 YYYY-MM-DD」是同一件事的第二份副本，已从那里移除。 -->
        <div v-if="item?.created_at" class="pd-fact wqv-created">
          <dt class="pd-fact__label">添加自选日</dt>
          <dd class="pd-fact__value">{{ formatDate(item.created_at) }}</dd>
        </div>
        <div v-if="item?.next_review_date" class="pd-fact">
          <dt class="pd-fact__label">下次复盘</dt>
          <dd class="pd-fact__value">
            {{ formatDate(item.next_review_date) }}
          </dd>
        </div>
      </dl>
    </div>
  </DrawerSection>
</template>
