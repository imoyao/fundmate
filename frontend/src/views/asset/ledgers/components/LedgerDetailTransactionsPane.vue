<template>
  <!-- 交易记录 Tab -->
  <el-tab-pane label="交易记录" name="transactions">
    <!-- 表格 + 行操作走全站统一的 TransactionTableWithActions（#2104 / 2026-12-24 收敛）：
         此前详情页 / 账本 Tab / 持仓抽屉三套表格，字段名（type vs txn_type）、日期口径
         （trade_date vs confirm_date）、类型着色、手续费列全不一致；行操作也各写一份。
         本容器只负责分页与「保存后刷哪些数据」。 -->
    <TransactionTableWithActions
      :rows="rows"
      :reload="reloadRows"
      mode="full"
      show-asset
      show-fee
      sortable
    />
    <div
      v-if="p.transactionsTotal === 0"
      class="text-center py-8"
      :style="{ color: 'var(--text-tertiary-ink)' }"
    >
      暂无交易记录
    </div>
    <div v-if="p.transactionsTotal > 0" class="flex justify-end mt-4">
      <el-pagination
        v-model:current-page="p.transactionsPage"
        :page-size="p.transactionsPageSize"
        layout="prev, pager, next"
        :total="p.transactionsTotal"
        small
        @current-change="p.loadTransactions"
      />
    </div>
  </el-tab-pane>
</template>

<script setup lang="ts">
import { computed, reactive } from "vue";
import TransactionTableWithActions from "@/components/TransactionTable/WithActions.vue";
import type { TransactionRow } from "@/components/TransactionTable/model";
import type { useLedgerDetailPage } from "../composables/useLedgerDetailPage";

defineOptions({ name: "LedgerDetailTransactionsPane" });

// #980 P1-C 拆分自 detail.vue：交易记录 Tab 面板（公共表格 + 分页 + 刷新编排）。
// 行适配：LedgerTxnRow.txn_type → TransactionRow.type（字段名唯一分歧，其余同名）。
const props = defineProps<{ page: ReturnType<typeof useLedgerDetailPage> }>();
const p = reactive(props.page);

const rows = computed<TransactionRow[]>(() =>
  p.transactionsList.map(r => ({ ...r, type: r.txn_type }))
);

/** 编辑 / 删除后：流水、概览、持仓行一起刷（份额与成本已被后端重算） */
function reloadRows() {
  return Promise.all([
    p.loadTransactions(p.transactionsPage),
    p.loadSummary(),
    p.loadHoldings(p.holdingsPage)
  ]);
}
</script>
