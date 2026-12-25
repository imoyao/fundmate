<script setup lang="ts">
/**
 * 交易流水表 + 行操作（编辑 / 删除）的表格形态（2026-12-24 收敛）。
 *
 * 控制流与弹窗在 `TransactionActionProvider`（表格 / 时间线共用）；本组件只负责
 * 把 provider 的 `openEdit / onDelete / editBlocked` 接进 `TransactionTable`，
 * 并把宿主的列 props / `#extra-columns` 透传下去。
 *
 * 为什么必须走本组件：`TransactionTable` 只统一了表头 / 列 / 折叠 / 格式，
 * 行操作控制流此前散在五个容器里（全局流水页 / 账户详情 / 持仓抽屉 / 产品详情 /
 * 对账投资轨迹），产品详情页就漏接了编辑删除。现在「表格 + 行操作」只有这一条路，
 * 新增页面用本组件即自动获得两个动作与统一的刷新 / 确认文案。
 */
import TransactionTable from "./index.vue";
import TransactionActionProvider from "./TransactionActionProvider.vue";
import type { TransactionRow } from "./model";
import type { TxnRecordLike } from "./transactionEdit/transactionEditModel";

defineOptions({ name: "TransactionTableWithActions", inheritAttrs: false });

defineProps<{
  rows: TransactionRow[];
  /** 与 TransactionTable 同口径：compact = 单标的 / 抽屉，full = 全量多产品列 */
  mode: "compact" | "full";
  /** 保存 / 删除成功后重拉宿主数据（封装各页不同的刷新影响面） */
  reload: () => Promise<unknown> | unknown;
  /** 编辑弹窗用：资产类型（缺省从行上兜底） */
  assetType?: string | null;
  /** 编辑弹窗用：产品代码（缺省从行上兜底） */
  symbol?: string | null;
  /** 覆盖默认编辑置灰判据（默认 transactionEditBlockReason） */
  editDisabledReason?: (row: TransactionRow) => string;
  /** 覆盖默认删除确认文案（默认 transactionDeleteConfirmText） */
  deleteConfirmText?: (row: TransactionRow) => string;
}>();

const emit = defineEmits<{
  saved: [data: TxnRecordLike];
  deleted: [row: TransactionRow];
  changed: [id?: number];
}>();
</script>

<template>
  <TransactionActionProvider
    :reload="reload"
    :asset-type="assetType"
    :symbol="symbol"
    :edit-disabled-reason="editDisabledReason"
    :delete-confirm-text="deleteConfirmText"
    @saved="emit('saved', $event)"
    @deleted="emit('deleted', $event)"
    @changed="emit('changed', $event)"
  >
    <template #default="{ openEdit, onDelete, editBlocked }">
      <TransactionTable
        v-bind="$attrs"
        :rows="rows"
        :mode="mode"
        show-edit
        show-delete
        :edit-disabled-reason="editBlocked"
        @edit="openEdit"
        @delete="onDelete"
      >
        <template #extra-columns="slotProps">
          <slot name="extra-columns" v-bind="slotProps ?? {}" />
        </template>
      </TransactionTable>
    </template>
  </TransactionActionProvider>
</template>
