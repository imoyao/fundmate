<!--
  LedgerDetailClearedSection · 账户详情页页尾「清仓轮次」

  为什么放页尾：账户详情页的动线是「这个账户现在有什么（概览/同步/资金流动/持仓）
  → 这些钱怎么来的（清仓复盘）」。清仓是**结论**，放前面会把「当前持仓」挤下去；
  它也不该插在持仓与流水中间——那两个是管理语境，这个是复盘语境。

  为什么是月度卡片而不是表格：见 `ClearedCycleCards` 文件头（表格在复盘页已有）。

  为什么独立成组件：`ledgers/detail.vue` 已 380 行，再加区块必破 400 行门槛
  （`scripts/check_vue_size.mjs`）。父页面只留一行挂载 + 一行锚点登记。

  取数：`include_legs` / `include_open` / `include_post_clear` 全开——列表与抽屉共用
  同一份响应，抽屉不再单独请求（两处各取一次，参数一漂就会出现「列表 +594、抽屉
  +612」）。账户口径下周期量有限，多带的体积可接受。
-->
<template>
  <CardBlock id="nav-cleared" class="mt-4">
    <SectionHeader title="清仓轮次" :info="sectionInfo">
      <template #action>
        <span v-if="summary.cycle_count > 0" class="cleared-ledger__count">
          {{ summary.product_count }} 只 · {{ summary.cycle_count }} 轮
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

    <div class="cleared-ledger__range">
      <SegmentedControl
        v-model="range"
        :options="CLEARED_RANGE_OPTIONS"
        size="small"
        aria-label="清仓轮次时间范围"
        @change="load"
      />
    </div>

    <div v-if="loading" class="cleared-ledger__loading">
      <el-skeleton :rows="3" animated />
    </div>

    <template v-else>
      <ClearedCycleCards
        v-if="cycles.length || openCycles.length"
        :cycles="cycles"
        :open-cycles="openCycles"
        @select="openDrawer"
      />
      <p v-else class="cleared-ledger__empty">
        该账户暂无已清仓轮次（标的卖出且份额归零后自动归档）
      </p>
    </template>

    <ClearedCycleDrawer v-model="drawerVisible" :cycle="selected" />
  </CardBlock>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import {
  getClearedCycles,
  type ClearedCycle,
  type ClearedCyclesSummary
} from "@/api/summary";
import {
  CLEARED_RANGE_OPTIONS,
  rangeStartDate,
  type ClearedRangeKey
} from "@/views/asset/cleared-cycles/helpers";
import ClearedCycleCards from "@/views/asset/cleared-cycles/ClearedCycleCards.vue";
import ClearedCycleDrawer from "@/views/asset/cleared-cycles/ClearedCycleDrawer.vue";

defineOptions({ name: "LedgerDetailClearedSection" });

const props = defineProps<{
  ledgerId: number;
}>();

/** 零值汇总：初始态与失败态共用，避免两处字面量漂移（漏字段 tsc 会报） */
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
const range = ref<ClearedRangeKey>("all");
const loading = ref(true);
const drawerVisible = ref(false);
const selected = ref<ClearedCycle | null>(null);

/** 请求序号：切档位比接口快时，慢返回的旧请求不能覆盖新结果 */
let reqSeq = 0;

const load = async () => {
  const seq = ++reqSeq;
  loading.value = true;
  try {
    const res = await getClearedCycles({
      ledger_id: props.ledgerId,
      start_date: rangeStartDate(range.value) ?? undefined,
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
    // 汇总必须一起清：只清明细会让页头「N 只 · M 轮」与空表并存，比空态更误导
    cycles.value = [];
    openCycles.value = [];
    summary.value = emptySummary();
  } finally {
    if (seq === reqSeq) loading.value = false;
  }
};

onMounted(load);

// 换账户：清空再取（旧口径的数字配新账户比空态更坏）
watch(
  () => props.ledgerId,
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

/**
 * 口径说明：这段文字要能让用户**自己复核**，所以写清三件事——
 * 周期怎么切、盈亏怎么算、哪些不算。
 */
const sectionInfo = computed(() => {
  const base =
    "按「首买 → 份额归零」切轮次，只统计本账户内的流水；盈亏由 FIFO 配对自算（卖出回款 − 配对买入成本），不读流水上的 realized_pnl 列；时间范围按末卖日裁剪；默认剔除货币基金 / 逆回购 / 现金。「进行中」是卖过但没卖完的轮次，只显示已落袋部分，不计入上方汇总。";
  const s = summary.value;
  if (s.cycle_count > s.sample_count) {
    return `${base}；${s.cycle_count - s.sample_count} 轮因部分配对（先卖后买 / 缺买入流水）不可算，未计入累计与胜率`;
  }
  return base;
});
</script>

<style scoped>
.cleared-ledger__count {
  display: inline-flex;
  gap: 4px;
  align-items: baseline;
  font-size: var(--el-font-size-small, 13px);
  color: var(--text-tertiary-ink);
}

.cleared-ledger__range {
  display: flex;
  justify-content: flex-end;
  margin-bottom: var(--space-compact, 12px);
}

.cleared-ledger__loading {
  padding: var(--space-3, 12px) 0;
}

.cleared-ledger__empty {
  padding: var(--space-4, 16px) 0;
  margin: 0;
  font-size: var(--el-font-size-small, 13px);
  color: var(--text-tertiary-ink);
}
</style>
