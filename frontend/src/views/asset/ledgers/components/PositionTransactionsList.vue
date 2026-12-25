<template>
  <DrawerSection title="交易记录">
    <template #action>共 {{ transactionsTotal }} 条</template>

    <!-- 加载态：3 行骨架（纯装饰，`aria-hidden` 让读屏只念一次状态即可） -->
    <div v-if="loadingTransactions" class="pt-skeleton" aria-hidden="true">
      <div v-for="row in 3" :key="row" class="pt-skeleton__row" />
    </div>

    <template v-else>
      <!-- 表格 + 行操作走全站统一的 TransactionTableWithActions（#2104 / 2026-12-24 收敛）。
           抽屉单持仓视图：无产品列（抽屉头部已显示持仓名）、无账户列，
           基金品类走「确认净值/确认份额」标签（fund 确认语义）。 -->
      <TransactionTableWithActions
        :rows="rows"
        :reload="fetchTransactions"
        :asset-type="assetType"
        :symbol="symbol"
        :delete-confirm-text="deleteConfirmText"
        mode="compact"
        show-fee
        :price-label="isFund ? '确认净值' : '单价'"
        :quantity-label="isFund ? '确认份额' : '数量'"
        @changed="emit('changed', $event)"
      />

      <p v-if="transactionsList.length === 0" class="pd-hint pt-empty">
        暂无交易记录
      </p>
    </template>
  </DrawerSection>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { getPositionTransactions } from "@/api/positions";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import TransactionTableWithActions from "@/components/TransactionTable/WithActions.vue";
import {
  isTransferRow,
  type TransactionRow
} from "@/components/TransactionTable/model";
import { transactionDeleteConfirmText } from "@/utils/transactionDeleteConfirm";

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

/** 删除确认里点明是哪只持仓（抽屉头部有名称，表格行只有代码） */
function deleteConfirmText(row: TransactionRow): string {
  const label =
    props.positionName || row.position_name || props.symbol || "该持仓";
  return transactionDeleteConfirmText(label, {
    isTransfer: isTransferRow(row) || Boolean(row.transfer_group)
  });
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
