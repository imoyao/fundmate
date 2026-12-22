<template>
  <section v-if="items.length" class="dsch">
    <SectionHeader title="最近补建的已清仓持仓" />
    <ul class="dsch__list">
      <li v-for="item in items" :key="item.log_id" class="dsch__row">
        <div class="dsch__main">
          <span class="dsch__title">
            {{ reconGroupTitle(item.symbol, item.name, true) }}
          </span>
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
            text
            type="primary"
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
  </section>
</template>

<script setup lang="ts">
import { useRouter } from "vue-router";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { SettleClearedHistoryItem } from "@/api/reconciliation";
import {
  reconCount,
  reconGroupTitle,
  reconLedgerName
} from "../utils/reconDisplay";
import { settleClearedLedgerRoute } from "../utils/settleClearedTrail";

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

function goLedger(item: SettleClearedHistoryItem): void {
  const route = ledgerRoute(item);
  if (route) void router.push(route);
}
</script>

<style scoped>
.dsch {
  padding: 12px 14px;
  margin-bottom: 12px;
  background: var(--bg-soft);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.dsch__list {
  padding: 0;
  margin: 0;
  list-style: none;
}

.dsch__row {
  display: flex;
  gap: 10px;
  align-items: center;
  justify-content: space-between;
  padding: 8px 0;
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

.dsch__title {
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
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
</style>
