<template>
  <DrawerSection title="交易记录">
    <template #action>共 {{ transactionsTotal }} 条</template>

    <!-- 加载态：3 行骨架（纯装饰，`aria-hidden` 让读屏只念一次状态即可） -->
    <div v-if="loadingTransactions" class="pt-skeleton" aria-hidden="true">
      <div v-for="row in 3" :key="row" class="pt-skeleton__row" />
    </div>

    <template v-else>
      <!-- 表格本体走全站统一的 TransactionTable（#2104 验收「同一组件」）。
           抽屉单持仓视图：无产品列（抽屉头部已显示持仓名）、无账户列，
           基金品类走「确认净值/确认份额」标签（fund 确认语义）。 -->
      <TransactionTable
        :rows="rows"
        mode="compact"
        show-fee
        show-edit
        show-delete
        :price-label="isFund ? '确认净值' : '单价'"
        :quantity-label="isFund ? '确认份额' : '数量'"
        @edit="openEdit"
        @delete="onDelete"
      />

      <p v-if="transactionsList.length === 0" class="pd-hint pt-empty">
        暂无交易记录
      </p>
    </template>

    <!-- 行内编辑弹窗 -->
    <TransactionEditDialog
      v-model="editDialogVisible"
      :transaction="editingTxn"
      :asset-type="assetType"
      :symbol="symbol"
      @saved="handleSaved"
    />
  </DrawerSection>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { getPositionTransactions } from "@/api/positions";
import { deleteTransaction } from "@/api/transaction";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import TransactionTable from "@/components/TransactionTable/index.vue";
import {
  isTransferRow,
  type TransactionRow
} from "@/components/TransactionTable/model";
import { errorMessageOf } from "@/utils/errorMessage";
import { transactionDeleteConfirmText } from "@/utils/transactionDeleteConfirm";
import { reloadAfterDividendEdit } from "./transactionEdit/transactionEditModel";
import TransactionEditDialog from "./TransactionEditDialog.vue";

/**
 * 持仓抽屉的交易明细列表（#980 拆分自 `PositionTransactionsDrawer.vue`）。
 *
 * 抽屉是 `destroy-on-close` 的，所以「每次打开重取、关闭即重置」由挂载/销毁天然满足，
 * 不需要父级的 `watch(visible)` + `resetState()` 组合。
 *
 * 设计变更（§6.1 / §6.2）：「共 N 条」从独立一行并进区块标题右侧；
 * 「已加载全部交易记录」删除（运行时自证不是内容）；加载态从一行文案换成 3 行骨架，
 * 免得表格出现前抽屉高度先塌再弹。
 */
defineOptions({ name: "PositionTransactionsList" });

const props = withDefaults(
  defineProps<{
    positionId?: number | string | null;
    assetType?: string | null;
    symbol?: string | null;
    /** 持仓名称（删除确认文案里点明是哪只，避免删错） */
    positionName?: string | null;
    /** 基金品类：表头用「确认净值 / 确认份额」 */
    isFund?: boolean;
  }>(),
  {
    positionId: null,
    assetType: null,
    symbol: null,
    positionName: null,
    isFund: false
  }
);

/** 删除/编辑成功后通知外层：后端会按剩余流水重算份额与成本，抽屉外的持仓行与概览都过期了 */
const emit = defineEmits<{ changed: [id: number | undefined] }>();

// 交易记录状态
interface PositionTxnRow {
  id?: number;
  ledger_id?: number | null;
  position_id?: number | null;
  symbol?: string | null;
  asset_type?: string | null;
  txn_type?: string;
  /** 展示类型（设计 §3.4）：转换腿 = convert */
  display_type?: string | null;
  /** 转换腿的组信息 */
  conversion?: import("@/api/transactions").ConversionMeta | null;
  /** 转托管腿的组信息 */
  transfer?: import("@/api/transactions").TransferMeta | null;
  quantity?: number | null;
  price?: number | null;
  amount?: number | null;
  fee?: number | null;
  trade_date?: string | null;
  confirm_date?: string | null;
  notes?: string | null;
  import_hash?: string | null;
  /** 分红方式：非 null = 分红行，保存后需重拉列表（配对行可能增删） */
  dividend_mode?: import("@/constants").DividendMode | null;
  reinvest_nav?: number | null;
  reinvest_shares?: number | null;
}
const asTxnRow = (v: unknown): PositionTxnRow => v as PositionTxnRow;

const loadingTransactions = ref(false);
const transactionsList = ref<PositionTxnRow[]>([]);
const transactionsTotal = ref(0);

/** 适配公共表格行：txn_type → type（spread 保留原字段，编辑弹窗所需的
    notes / import_hash 运行时仍在，仅类型层面不收）。 */
const rows = computed<TransactionRow[]>(() =>
  transactionsList.value.map(
    r => ({ ...r, type: r.txn_type }) as TransactionRow
  )
);

// 获取交易明细 API 调用
async function fetchTransactions() {
  if (!props.positionId) return;

  loadingTransactions.value = true;
  try {
    const res = await getPositionTransactions(props.positionId as number);
    // 根据后端实际返回格式解析（分页信封 / 裸数组两种都在线上出现过，
    // 故这里按 unknown 收窄，不用 any）
    const data: unknown = res?.data;

    if (data && typeof data === "object" && "items" in data) {
      const page = data as { items?: unknown; total?: unknown };
      transactionsList.value = Array.isArray(page.items) ? page.items : [];
      transactionsTotal.value = typeof page.total === "number" ? page.total : 0;
    } else {
      transactionsList.value = Array.isArray(data) ? data : [];
      transactionsTotal.value = transactionsList.value.length;
    }
  } catch {
    transactionsList.value = [];
    transactionsTotal.value = 0;
  } finally {
    loadingTransactions.value = false;
  }
}

// 行内编辑
const editDialogVisible = ref(false);
const editingTxn = ref<PositionTxnRow | null>(null);

function openEdit(row: unknown) {
  editingTxn.value = asTxnRow(row);
  editDialogVisible.value = true;
}

function handleSaved(raw: unknown) {
  const data = asTxnRow(raw);
  if (
    reloadAfterDividendEdit(data, fetchTransactions, () =>
      emit("changed", data?.id)
    )
  )
    return;
  const idx = transactionsList.value.findIndex(t => t.id === data?.id);
  if (idx !== -1) {
    Object.assign(transactionsList.value[idx], {
      quantity: data.quantity,
      price: data.price,
      amount: data.amount,
      fee: data.fee,
      trade_date: data.trade_date || data.confirm_date || null,
      confirm_date: data.confirm_date,
      notes: data.notes,
      import_hash: data.import_hash
    });
  }
  // 改数量/价格同样会改份额与成本，外层持仓行过期
  emit("changed", data?.id);
}

/**
 * 删除单笔流水（DELETE /api/transactions/<id>/，后端随后按剩余流水重算持仓）。
 *
 * 为什么要确认框：删掉建仓那笔后该持仓会失去成本来源（后续只剩卖出/分红），
 * 只剩浮盈而没有成本基准，纠错成本比删一笔高得多。
 * 确认文案是共享纯函数 transactionDeleteConfirmText（对账抽屉投资轨迹同用，
 * 禁止再抄第二份），这里只接弹窗与删除后的刷新控制流。
 */
async function onDelete(row: unknown) {
  const raw = asTxnRow(row);
  if (raw.id == null) return;
  const txn = {
    ...raw,
    id: raw.id,
    type: raw.txn_type || ""
  } as TransactionRow;

  const label = props.positionName || props.symbol || "该持仓";
  const isTransfer = isTransferRow(txn) || Boolean(txn.transfer_group);
  try {
    await ElMessageBox.confirm(
      transactionDeleteConfirmText(label, { isTransfer }),
      isTransfer ? "删除整组转托管？" : "删除这笔交易？",
      { confirmButtonText: "删除", cancelButtonText: "取消", type: "warning" }
    );
  } catch {
    return; // 用户取消
  }

  try {
    const res = await deleteTransaction(txn.id);
    const deletedCount = res?.data?.deleted_count ?? 1;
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
    await fetchTransactions();
    emit("changed", txn.id);
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "删除失败");
  }
}

onMounted(() => fetchTransactions());
</script>

<style scoped lang="scss">
/* 加载骨架：3 行等宽假表格行，纯装饰 */
.pt-skeleton {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.pt-skeleton__row {
  height: var(--space-loose);
  background: var(--bg-soft);
  border-radius: var(--radius-sm);
}

.pt-empty {
  margin-top: var(--space-3);
  text-align: center;
}
</style>
