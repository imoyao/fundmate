<script setup lang="ts">
/**
 * 交易行操作的**唯一控制流**（2026-12-24 收敛）：编辑弹窗 + 删除确认 + 刷新。
 *
 * 以「无渲染 provider + 作用域插槽」的形式给两种行形态共用：
 * - 表格：`TransactionTable/WithActions.vue`；
 * - 流水线时间线：`transactionList/TransactionList.vue`（`TransactionTimelineRow`）。
 *
 * 宿主拿到的 `openEdit` / `onDelete` / `editBlocked` 是唯一入口；弹窗只在本组件渲染。
 * 守卫 `scripts/guard_transaction_edit_single_source.mjs` 只允许本组件出现
 * `TransactionEditDialog`，新增行形态必须复用本 provider。
 */
import { computed, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import TransactionEditDialog from "./TransactionEditDialog.vue";
import type { TxnRecordLike } from "./transactionEdit/transactionEditModel";
import type { TransactionRow } from "./model";
import { isTransferRow } from "./model";
import { deleteTransaction } from "@/api/transaction";
import { transactionEditBlockReason } from "@/utils/transactionEditBlock";
import { transactionDeleteConfirmText } from "@/utils/transactionDeleteConfirm";
import { errorMessageOf } from "@/utils/errorMessage";

defineOptions({ name: "TransactionActionProvider" });

const props = defineProps<{
  /** 保存 / 删除成功后重拉宿主数据（各页刷新影响面不同，由宿主决定） */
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
  /** 任一行变更完成（宿主据 id 做额外刷新） */
  changed: [id?: number];
}>();

defineSlots<{
  default(props: {
    openEdit: (row: TransactionRow) => void;
    onDelete: (row: TransactionRow) => void;
    editBlocked: (row: TransactionRow) => string;
  }): unknown;
}>();

const editVisible = ref(false);
const editingTxn = ref<TransactionRow | null>(null);

const assetTypeForDialog = computed(() => props.assetType ?? undefined);
const symbolForDialog = computed(() => props.symbol ?? undefined);

function editBlocked(row: TransactionRow): string {
  return props.editDisabledReason?.(row) ?? transactionEditBlockReason(row);
}

function openEdit(row: TransactionRow): void {
  if (editBlocked(row)) return;
  editingTxn.value = row;
  editVisible.value = true;
}

async function refresh(): Promise<void> {
  try {
    await props.reload();
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "刷新失败");
  }
}

async function onSaved(data: TxnRecordLike): Promise<void> {
  await refresh();
  emit("saved", data);
  emit("changed", data?.id);
}

function confirmTextFor(row: TransactionRow): string {
  const custom = props.deleteConfirmText?.(row);
  if (custom) return custom;
  const label = row.position_name || row.symbol || "该持仓";
  return transactionDeleteConfirmText(label, {
    isTransfer: isTransferRow(row) || Boolean(row.transfer_group)
  });
}

async function onDelete(row: TransactionRow): Promise<void> {
  const isTransfer = isTransferRow(row) || Boolean(row.transfer_group);
  try {
    await ElMessageBox.confirm(
      confirmTextFor(row),
      isTransfer ? "删除整组转托管？" : "删除这笔交易？",
      { confirmButtonText: "删除", cancelButtonText: "取消", type: "warning" }
    );
  } catch {
    return;
  }

  try {
    const res = await deleteTransaction(row.id);
    const deletedCount = res?.data?.deleted_count ?? 1;
    const label = row.position_name || row.symbol || "该持仓";
    if (res?.data?.orphan_leg) {
      ElMessage.success(`已清理「${label}」的转托管残留，持仓已重算`);
    } else if (deletedCount > 1) {
      ElMessage.success(
        `已删除「${label}」的整组转托管（${deletedCount} 条），持仓已重算`
      );
    } else {
      // #3871：成功提示带对象（哪一笔），保留「持仓已重算」这一影响说明
      ElMessage.success(`已删除「${label}」，持仓已重算`);
    }
    await refresh();
    emit("deleted", row);
    emit("changed", row.id);
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "删除失败");
  }
}
</script>

<template>
  <slot
    :open-edit="openEdit"
    :on-delete="onDelete"
    :edit-blocked="editBlocked"
  />

  <TransactionEditDialog
    v-model="editVisible"
    :transaction="editingTxn"
    :asset-type="assetTypeForDialog"
    :symbol="symbolForDialog"
    @saved="onSaved"
  />
</template>
