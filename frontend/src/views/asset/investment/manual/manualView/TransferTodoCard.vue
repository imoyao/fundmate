<script setup lang="ts">
/**
 * 记账页顶部的「待转托管 / 待卖出」卡（设计见
 * `docs/working-notes/lof-arbitrage-entry-flow-2026-12-06.md` §3）。
 *
 * 只做呈现与事件，判据与状态全在 `useTransferTodo`（派生在后端
 * `services/lof_transfer_todo`）。为什么要这张卡：转托管是「场外申购 → 转场内 →
 * 场内卖出」三段里的中间一段，跨几天到几周，用户忘掉第二步是必然；卡片把
 * 「还有一步没完」摆在他每次记账都能看到的位置。
 *
 * 两个动作都**预填**而不是让用户重选：转托管交出 `position_id`（份额/场所/成本
 * 由后端按持仓算），卖出交出预填 id——不再让人在下拉里翻出那只基金。
 */
import { IconifyIconOffline } from "@/components/ReIcon";
import type { PendingTransferItem, ReadyToSellItem } from "@/api/positions";

const props = withDefaults(
  defineProps<{
    pending: PendingTransferItem[];
    ready: ReadyToSellItem[];
    loading?: boolean;
    /** 账户类型表：只有证券账户能转托管（基金账户没有场内一侧） */
    ledgerTypes?: Record<number, string>;
  }>(),
  { loading: false, ledgerTypes: () => ({}) }
);

const emit = defineEmits<{
  (e: "transfer", item: PendingTransferItem): void;
  (e: "sell", item: ReadyToSellItem): void;
  (e: "dismiss", item: PendingTransferItem): void;
}>();

/** 转托管只在证券账户可用：基金 / 银行账户没有场内一侧，按钮置灰并说明原因 */
function canTransfer(item: PendingTransferItem): boolean {
  if (!item.ledger_id) return false;
  const type = props.ledgerTypes[item.ledger_id];
  return type === "stock";
}

function reasonText(item: PendingTransferItem): string {
  if (item.reason === "exchange_trace") return "场内有交易记录，场外仍有余额";
  if (!item.transferable_now && item.estimated_ready_date) {
    return `预计 ${item.estimated_ready_date} 可转场内`;
  }
  return "份额已到账，可转场内";
}
</script>

<template>
  <section
    v-if="pending.length || ready.length"
    class="todo-card"
    aria-label="转托管待办"
  >
    <header class="todo-head">
      <IconifyIconOffline icon="ep:refresh-right" class="todo-icon" />
      <span class="todo-title">套利待办</span>
      <span v-if="loading" class="todo-hint">刷新中…</span>
      <span v-else class="todo-hint">
        {{ pending.length + ready.length }} 项待完成
      </span>
    </header>

    <ul v-if="pending.length" class="todo-list">
      <li
        v-for="item in pending"
        :key="`p-${item.position_id}`"
        class="todo-row"
      >
        <div class="todo-main">
          <span class="todo-symbol">{{ item.symbol }}</span>
          <span class="todo-name">{{ item.name || "—" }}</span>
          <span class="todo-quantity">场外 {{ item.quantity }} 份</span>
        </div>
        <div class="todo-meta">
          <span class="text-xs">{{ item.ledger_name || "—" }}</span>
          <span class="text-xs todo-reason">{{ reasonText(item) }}</span>
        </div>
        <div class="todo-actions">
          <el-button
            type="primary"
            size="small"
            :disabled="!canTransfer(item)"
            :title="
              canTransfer(item)
                ? ''
                : '该账户不是证券账户，转托管需在证券账户操作'
            "
            @click="emit('transfer', item)"
          >
            转场内
          </el-button>
          <el-button text size="small" @click="emit('dismiss', item)">
            本次忽略
          </el-button>
        </div>
      </li>
    </ul>

    <ul v-if="ready.length" class="todo-list">
      <li v-for="item in ready" :key="`s-${item.position_id}`" class="todo-row">
        <div class="todo-main">
          <span class="todo-symbol">{{ item.symbol }}</span>
          <span class="todo-name">{{ item.name || "—" }}</span>
          <span class="todo-quantity">场内 {{ item.quantity }} 份</span>
        </div>
        <div class="todo-meta">
          <span class="text-xs">{{ item.ledger_name || "—" }}</span>
          <span class="text-xs todo-reason">
            已转场内{{
              item.transferred_on ? `（${item.transferred_on}）` : ""
            }}，待卖出
          </span>
        </div>
        <div class="todo-actions">
          <el-button size="small" @click="emit('sell', item)">去卖出</el-button>
        </div>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.todo-card {
  padding: 16px 20px;
  background-color: var(--bg-soft);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}

.todo-head {
  display: flex;
  gap: 8px;
  align-items: center;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--border-subtle);
}

.todo-icon {
  color: var(--brand-ink);
}

.todo-title {
  font-weight: 600;
  color: var(--text-primary);
}

.todo-hint {
  margin-left: auto;
  color: var(--text-secondary);
}

.todo-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-top: 12px;
}

.todo-row {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
}

.todo-main {
  display: flex;
  gap: 8px;
  align-items: baseline;
  min-width: 0;
}

.todo-symbol {
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.todo-name {
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text-secondary);
  white-space: nowrap;
}

.todo-quantity {
  color: var(--text-primary);
}

.todo-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  color: var(--text-tertiary-ink);
}

.todo-reason {
  color: var(--text-secondary);
}

.todo-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-left: auto;
}
</style>
