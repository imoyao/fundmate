<script setup lang="ts">
/**
 * 记账页顶部的「待转托管 / 待卖出」卡（设计见
 * `docs/working-notes/lof-arbitrage-entry-flow-2026-12-06.md` §3）。
 *
 * 只做呈现与事件，判据与状态全在 `useTransferTodo`（派生在后端
 * `services/position/lof_transfer_todo`）。为什么要这张卡：转托管是「场外申购 → 转场内 →
 * 场内卖出」三段里的中间一段，跨几天到几周，用户忘掉第二步是必然；卡片把
 * 「还有一步没完」摆在他每次记账都能看到的位置。
 *
 * 两个动作都**预填**而不是让用户重选：转托管交出 `position_id`（份额/场所/成本
 * 由后端按持仓算），卖出交出预填 id——不再让人在下拉里翻出那只基金。
 */
import { ref } from "vue";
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

/**
 * 默认**折叠**：待办是「提醒」，不是「内容」。
 *
 * 展开态常驻时，三条待办会把账户选择、操作类型、表单整体顶下去半屏——
 * 用户每次进来先看到一屏「别的基金」而不是自己要记的那笔账（体验反馈 2026-12-08）。
 * 折叠后仍满足本卡的初衷：条数 + 「查看」在视线第一屏，点一下就是明细。
 *
 * 状态只放组件内（不落 localStorage）：每次打开记账页都是干净的一次记账，
 * 上次展开过不代表这次还要看。
 */
const expanded = ref(false);

/** 折叠体的 id：`aria-controls` 要指向真实存在的节点（展开时才渲染，故用固定 id） */
const bodyId = "transfer-todo-body";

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
    <header>
      <!-- 展开入口：整条标题栏即按钮（键盘 Enter/Space 原生可达），
           不要另挂一个「详情」小链接——那会让折叠态多出一个孤立的可点区域。 -->
      <button
        type="button"
        class="todo-head"
        :aria-expanded="expanded"
        :aria-controls="bodyId"
        @click="expanded = !expanded"
      >
        <IconifyIconOffline icon="ep:refresh-right" class="todo-icon" />
        <span class="todo-title">套利待办</span>
        <span v-if="loading" class="todo-hint">刷新中…</span>
        <span v-else class="todo-hint">
          {{ pending.length + ready.length }} 项待完成
        </span>
        <span class="todo-toggle">{{ expanded ? "收起" : "查看" }}</span>
        <IconifyIconOffline
          icon="ep:arrow-down"
          class="todo-chevron"
          :class="{ 'is-open': expanded }"
        />
      </button>
    </header>

    <div v-if="expanded" :id="bodyId">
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
        <li
          v-for="item in ready"
          :key="`s-${item.position_id}`"
          class="todo-row"
        >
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
            <el-button size="small" @click="emit('sell', item)"
              >去卖出</el-button
            >
          </div>
        </li>
      </ul>
    </div>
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
  width: 100%;
  padding: 0;
  font: inherit;
  color: inherit;
  text-align: left;
  cursor: pointer;
  background: none;
  border: 0;
}

/* 折叠态没有内容接续，分隔线跟着「有没有展开」走 */
.todo-head[aria-expanded="true"] {
  padding-bottom: 12px;
  border-bottom: 1px solid var(--border-subtle);
}

.todo-head:focus-visible {
  outline: 2px solid var(--brand-ink);
  outline-offset: 2px;
  border-radius: var(--radius-sm);
}

.todo-toggle {
  margin-left: 4px;
  color: var(--text-tertiary-ink);
}

.todo-chevron {
  color: var(--text-tertiary-ink);
  transition: transform 200ms ease-out;
}

.todo-chevron.is-open {
  transform: rotate(180deg);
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
