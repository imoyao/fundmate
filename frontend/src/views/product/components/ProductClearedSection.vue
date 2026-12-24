<!--
  ProductClearedSection · 产品详情页「清仓轮次」

  解决的是这个洞：清仓后持仓行被删（`position_service.process_sell_or_withdraw`），
  详情页原来按 `has_position` 门控「我的持仓 / 交易记录」，于是**清仓用户点进自己
  买过的产品，一整个「我的」部分全没了**——想复盘只能去流水页一页页翻。

  现在门控改成 `has_history`（有没有过流水），本区块负责「一轮一轮」那一层：
  历次清仓 + 进行中（减过仓没卖完）的轮次，点开看轮内逐笔。

  **单标的不给胜率 / 盈亏比**：一个标的清过两三轮回，样本量撑不起比率，给出来只会
  被当成结论（复盘页那种跨标的口径才有统计意义）。这里只给「清过几轮 + 累计已实现」。

  无任何轮次时**整块不渲染**（不是空卡）：还在持有、从没卖过的标的，本区块没有话要说，
  留一张「暂无清仓记录」只是噪音；锚点随之消失，页内导航也不会留死链。
-->
<template>
  <CardBlock v-if="loading || hasAny" id="nav-cleared">
    <SectionHeader title="清仓轮次" :info="sectionInfo">
      <template #action>
        <span
          v-if="!loading && summary.cycle_count > 0"
          class="prod-cleared__count"
        >
          {{ summary.cycle_count }} 轮
          <template v-if="summary.realized_pnl_total !== null">
            · 累计
            <MoneyDisplay
              :value="summary.realized_pnl_total"
              show-sign
              auto-color
              size="sm"
            />
          </template>
        </span>
      </template>
    </SectionHeader>

    <div v-if="loading" class="prod-cleared__loading">
      <el-skeleton :rows="3" animated />
    </div>

    <ClearedCycleCards
      v-else
      :cycles="cycles"
      :open-cycles="openCycles"
      @select="openDrawer"
    />

    <ClearedCycleDrawer v-model="drawerVisible" :cycle="selected" />
  </CardBlock>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import {
  getClearedCycles,
  type ClearedCycle,
  type ClearedCyclesSummary
} from "@/api/summary";
import ClearedCycleCards from "@/views/asset/cleared-cycles/ClearedCycleCards.vue";
import ClearedCycleDrawer from "@/views/asset/cleared-cycles/ClearedCycleDrawer.vue";

defineOptions({ name: "ProductClearedSection" });

const props = defineProps<{
  symbol: string;
}>();

const emptySummary = (): ClearedCyclesSummary => ({
  cycle_count: 0,
  product_count: 0,
  sample_count: 0,
  win_count: 0,
  loss_count: 0,
  win_rate: null,
  profit_loss_ratio: null,
  avg_holding_days: null,
  realized_pnl_total: null,
  total_trade_count: 0,
  unrealized_count: null,
  caveats: []
});

const cycles = ref<ClearedCycle[]>([]);
const openCycles = ref<ClearedCycle[]>([]);
const summary = ref<ClearedCyclesSummary>(emptySummary());
const loading = ref(true);
const drawerVisible = ref(false);
const selected = ref<ClearedCycle | null>(null);

const hasAny = computed(
  () => cycles.value.length > 0 || openCycles.value.length > 0
);

/** 请求序号：切产品比接口快时，慢返回的旧请求不能覆盖新结果 */
let reqSeq = 0;

const load = async () => {
  const seq = ++reqSeq;
  loading.value = true;
  try {
    const res = await getClearedCycles({
      symbol: props.symbol,
      include_legs: true,
      include_open: true,
      include_post_clear: true
    });
    if (seq !== reqSeq) return;
    const data = res?.data;
    cycles.value = data?.cycles ?? [];
    openCycles.value = data?.open_cycles ?? [];
    summary.value = data?.summary ?? emptySummary();
  } catch {
    if (seq !== reqSeq) return;
    cycles.value = [];
    openCycles.value = [];
    summary.value = emptySummary();
  } finally {
    if (seq === reqSeq) loading.value = false;
  }
};

onMounted(load);

watch(
  () => props.symbol,
  () => {
    cycles.value = [];
    openCycles.value = [];
    summary.value = emptySummary();
    void load();
  }
);

const openDrawer = (cycle: ClearedCycle) => {
  selected.value = cycle;
  drawerVisible.value = true;
};

const sectionInfo = computed(
  () =>
    "按「首买 → 份额归零」切轮次（跨账户合并，同一只标的算一轮）；盈亏由 FIFO 配对自算并扣买卖双边手续费（买入费按份额摊入成本），不读流水上的 realized_pnl 列；收益率的分母是本轮峰值净投入本金，卖后回买的本金不重复计入；「进行中」是卖过但没卖完的轮次，只显示已落袋部分，不计入累计。单标的不展示胜率与盈亏比——样本太少，比率没有统计意义。"
);
</script>

<style scoped>
.prod-cleared__count {
  display: inline-flex;
  gap: 4px;
  align-items: baseline;
  font-size: var(--el-font-size-small, 13px);
  color: var(--text-tertiary-ink);
}

.prod-cleared__loading {
  padding: var(--space-3, 12px) 0;
}
</style>
