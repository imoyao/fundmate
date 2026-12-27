<template>
  <div class="dscbr">
    <p class="dscbr__title">
      已为 {{ result.settled.length }} 组补建已清仓持仓
    </p>
    <p class="dscbr__line">
      共保留 {{ settledTxnCount }} 条交易在账本里，未删除任何交易
    </p>
    <ul class="dscbr__list">
      <li v-for="row in result.settled" :key="row.log_id" class="dscbr__item">
        <div class="dscbr__main">
          <ReconProductDisplay :product="productOf(row)" />
          <span class="dscbr__meta">
            操作编号 #{{ row.log_id }} ·
            {{ reconLedgerName(row.ledger_name) }} · 持仓 #{{
              row.position_id
            }}
            · 保留 {{ reconCount(row.txn_count) }}交易
          </span>
        </div>
        <el-button
          v-if="ledgerRoute(row)"
          size="small"
          type="primary"
          plain
          @click="goLedger(row)"
        >
          去该账本查看
        </el-button>
      </li>
    </ul>
    <p v-if="result.skipped.length" class="dscbr__skip">
      另有 {{ reconCount(result.skipped.length, "组") }}未处理：{{
        skipSummary
      }}
    </p>
    <p v-if="undoSkippedNote" class="dscbr__skip">{{ undoSkippedNote }}</p>
    <div class="dscbr__actions">
      <el-button
        v-if="!undone && !undoSkippedNote"
        type="danger"
        plain
        :loading="undoing"
        @click="emit('undo')"
      >
        撤销这次处理
      </el-button>
      <p v-else-if="undone" class="dscbr__undone">这次处理已撤销</p>
    </div>
    <p class="dscbr__note">
      关闭弹窗后仍可在对账中心「最近补建的已清仓持仓」里逐条撤销。
    </p>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { useRouter } from "vue-router";
import type { SettleClearedBatchResult } from "@/api/reconciliation";
import { reconCount, reconLedgerName } from "../utils/reconDisplay";
import { reconProductOf } from "../utils/reconProduct";
import { settleClearedLedgerRoute } from "../utils/settleClearedTrail";
import ReconProductDisplay from "./ReconProductDisplay.vue";

type SettledRow = SettleClearedBatchResult["settled"][number];

const props = defineProps<{
  result: SettleClearedBatchResult;
  undone: boolean;
  undoing: boolean;
  undoSkippedNote: string;
}>();
const emit = defineEmits<{ undo: [] }>();
const router = useRouter();

const settledTxnCount = computed(() =>
  props.result.settled.reduce((sum, row) => sum + row.txn_count, 0)
);

const skipSummary = computed(() => {
  const counts = new Map<string, number>();
  for (const row of props.result.skipped) {
    const text = (row.reason ?? "").trim();
    if (!text) continue;
    counts.set(text, (counts.get(text) ?? 0) + 1);
  }
  return [...counts.entries()]
    .map(([text, n]) => (n > 1 ? `${text}（${n} 组）` : text))
    .join("；");
});

function ledgerRoute(row: SettledRow) {
  return settleClearedLedgerRoute(row.ledger_id, row.symbol);
}

function goLedger(row: SettledRow): void {
  const route = ledgerRoute(row);
  if (route) void router.push(route);
}

function productOf(row: SettledRow) {
  return reconProductOf(row.symbol, row.name);
}
</script>

<style scoped>
.dscbr__title {
  margin: 0 0 4px;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--color-success-ink);
}

.dscbr__line {
  margin: 0 0 10px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.dscbr__list {
  padding: 0;
  margin: 0 0 10px;
  list-style: none;
}

.dscbr__item {
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  padding: 8px 10px;
  margin-bottom: 6px;
  background: var(--bg-soft);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.dscbr__main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.dscbr__meta {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

.dscbr__skip {
  padding: 6px 10px;
  margin: 0 0 8px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--color-warning-ink);
  background: var(--color-warning-20);
  border-radius: var(--radius-sm);
}

.dscbr__actions {
  margin: 8px 0;
}

.dscbr__undone {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--color-info-ink);
}

.dscbr__note {
  margin: 6px 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}
</style>
