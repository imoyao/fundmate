<template>
  <ReconCard v-if="items.length" tag="section" class="dsch">
    <SectionHeader title="最近补建的已清仓持仓" />
    <ul class="dsch__list">
      <li v-for="item in items" :key="item.log_id" class="dsch__row">
        <div class="dsch__main">
          <ReconProductDisplay :product="productOf(item)" />
          <span class="dsch__meta">
            操作编号 #{{ item.log_id }} ·
            {{ reconLedgerName(item.ledger_name) }} · 持仓 #{{
              item.position_id
            }}
            · 保留 {{ reconCount(item.txn_count) }}交易
          </span>
          <span class="dsch__meta">
            清仓日 {{ item.cleared_at || "—" }}
            <template v-if="item.created_at">
              · 操作时间 {{ formatTime(item.created_at) }}
            </template>
          </span>
          <span v-if="!item.undoable" class="dsch__blocked">
            无法撤销：{{ item.undo_block_reason || "该持仓已发生变化" }}
          </span>
        </div>
        <div class="dsch__actions">
          <el-button
            v-if="ledgerRoute(item)"
            size="small"
            type="primary"
            plain
            @click="goLedger(item)"
          >
            去该账本查看
          </el-button>
          <el-button
            v-if="item.undoable"
            size="small"
            type="danger"
            plain
            :loading="busyLogId === item.log_id"
            @click="emit('undo', item)"
          >
            撤销
          </el-button>
        </div>
      </li>
    </ul>
  </ReconCard>
</template>

<script setup lang="ts">
import { useRouter } from "vue-router";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { SettleClearedHistoryItem } from "@/api/reconciliation";
import { reconCount, reconLedgerName } from "../utils/reconDisplay";
import { reconProductOf } from "../utils/reconProduct";
import { settleClearedLedgerRoute } from "../utils/settleClearedTrail";
import ReconCard from "./ReconCard.vue";
import ReconProductDisplay from "./ReconProductDisplay.vue";

defineProps<{
  items: SettleClearedHistoryItem[];
  busyLogId: number | null;
}>();
const emit = defineEmits<{ undo: [item: SettleClearedHistoryItem] }>();
const router = useRouter();

function ledgerRoute(item: SettleClearedHistoryItem) {
  return settleClearedLedgerRoute(item.ledger_id, item.symbol);
}

function formatTime(iso: string | null): string {
  if (!iso) return "";
  return iso.replace("T", " ").slice(0, 19);
}

function productOf(item: SettleClearedHistoryItem) {
  return reconProductOf(item.symbol, item.name);
}

function goLedger(item: SettleClearedHistoryItem): void {
  const route = ledgerRoute(item);
  if (route) void router.push(route);
}
</script>

<style scoped>
.dsch {
  margin-bottom: var(--space-3);
}

.dsch__list {
  padding: 0;
  margin: 0;
  list-style: none;
}

.dsch__row {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  padding: var(--space-2) 0;
  border-top: 1px solid var(--border-light);
}

.dsch__row:first-child {
  border-top: none;
}

.dsch__main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.dsch__meta {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

.dsch__blocked {
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--color-warning-ink);
}

.dsch__actions {
  display: flex;
  flex-shrink: 0;
  gap: 4px;
  align-items: center;
}

.dsch__actions :deep(.el-button + .el-button) {
  margin-left: 0;
}
</style>
