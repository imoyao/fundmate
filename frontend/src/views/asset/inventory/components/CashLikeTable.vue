<template>
  <CardBlock>
    <!-- 明细表与账户详情页共用一张（`CashLikeDetailTable`）：同一份类现金数据
         此前两页各写一张表，列名与字号都对不上。 -->
    <CashLikeDetailTable
      :items="items"
      :loading="loading"
      :total="total"
      show-ledger
      show-action
      @settle="openSettle"
    />
  </CardBlock>

  <el-dialog
    v-model="settleVisible"
    title="逆回购到期回款"
    :width="'var(--dialog-width-compact)'"
    :close-on-click-modal="false"
  >
    <!-- 与 ledgers/LedgerReverseRepoSettleDialog 同一张回款表单：日期 220 / 利息 150
         与整列不同宽，单列表单在根上收口（docs/design/account-dialog-form.md §4.1） -->
    <el-form label-width="86px" class="form-controls-full">
      <el-form-item label="产品">
        <span>{{ settleRow?.name }}（{{ settleRow?.symbol }}）</span>
      </el-form-item>
      <el-form-item label="回款笔次">
        <el-radio-group
          v-if="openLots.length"
          v-model="selectedLotId"
          class="settle-lots"
        >
          <el-radio v-for="lot in openLots" :key="lot.id" :value="lot.id">
            <span class="settle-lot__date">{{ lot.date || "日期缺失" }}</span>
            <span class="settle-lot__amount">
              {{ formatAmount(lot.outstanding_amount) }}
            </span>
          </el-radio>
        </el-radio-group>
        <span v-else class="cash-like-dialog-hint">没有可回款的在途本金</span>
      </el-form-item>
      <el-form-item label="结清本金">
        <span>{{ formatAmount(settlePrincipal) }}</span>
        <p class="cash-like-dialog-hint">
          按笔结清：每笔逆回购独立到期，金额恒等于该笔在途本金，不可拆分
        </p>
      </el-form-item>
      <el-form-item label="回款日">
        <el-date-picker
          v-model="settleDate"
          type="date"
          value-format="YYYY-MM-DD"
          :clearable="false"
          placeholder="选择到账日"
        />
      </el-form-item>
      <el-form-item label="利息">
        <el-input-number
          v-model="interest"
          :min="0"
          :precision="2"
          :controls="false"
          placeholder="0.00"
        />
        <p class="cash-like-dialog-hint">
          到期利息单独记一笔收益（不是本金），留空即无
        </p>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="settleVisible = false">取消</el-button>
      <el-button type="primary" :loading="settling" @click="submitSettle">
        登记回款
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
/**
 * 投资理财 · 「类现金」分组（2026-10-17）。
 *
 * 货基 / 逆回购在本仓**不建持仓行**（`position_id IS NULL` 的孤儿流水，
 * 口径见 `summary_service.orphan_money_fund_totals_by_ledger`），因此不会出现在
 * 上面的持仓明细表里，但它们是真实资产、已计入总资产。
 *
 * 这张表只回答「这些钱分别躺在哪个账户的哪个产品上」：
 * ① 只展示、不参与持仓盈亏与占比；② 金额不得再加进页面任何合计（双计）。
 *
 * 数据源 `GET /api/summary/cash-like/`（家庭级，按「账户 + 产品」归组）。
 *
 * 唯一写操作是逆回购「到期回款」（#3087）：导入只带来买入那一半，没有回款入口时
 * 在途本金只增不减。服务端整笔结清 + 利息单独成行，见 `api/ledger.ts::settleReverseRepo`。
 */
import { computed, ref } from "vue";
import { ElMessage } from "element-plus";
import CardBlock from "@/components/CardBlock/index.vue";
import CashLikeDetailTable from "@/components/CashLikeDetailTable/index.vue";
import type { CashLikeDetailRow } from "@/components/CashLikeDetailTable/types";
import type { CashLikeItem } from "@/api/summary";
import { settleReverseRepo } from "@/api/ledger";
import { formatAmount } from "@/utils/currency";
import { getErrorMessage } from "../helpers";

defineProps<{
  /** 类现金明细（调用方保证非空才渲染本组件） */
  items: CashLikeItem[];
  /** 合计（本金 + 收益，元） */
  total: number;
  loading?: boolean;
}>();

const emit = defineEmits<{
  /** 登记成功后由页面重新取数（本组件不持有数据源） */
  (e: "settled"): void;
}>();

const settleVisible = ref(false);
const settling = ref(false);
const settleRow = ref<CashLikeItem | null>(null);
const settleDate = ref("");
const interest = ref<number | undefined>(undefined);
const selectedLotId = ref<number | undefined>(undefined);

/** 该产品还「在途」的买入合约：同标的多笔各结各的，已回款的不再列 */
const openLots = computed(() =>
  (settleRow.value?.lots ?? []).filter(lot => lot.outstanding_amount > 0)
);
const selectedLot = computed(
  () =>
    openLots.value.find(lot => lot.id === selectedLotId.value) ??
    openLots.value[0] ??
    null
);
/** 本次要结清的本金：点名的这一笔；无 lot 时退回行净额（旧数据兜底） */
const settlePrincipal = computed(
  () =>
    selectedLot.value?.outstanding_amount ?? settleRow.value?.net_amount ?? 0
);

function todayIso(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

function openSettle(row: CashLikeDetailRow) {
  // 行来自页面下发的 `CashLikeItem`（含 ledger_id / lots）；共享表只依赖公共子集
  settleRow.value = row as CashLikeItem;
  settleDate.value = todayIso();
  interest.value = undefined;
  selectedLotId.value = openLots.value[0]?.id;
  settleVisible.value = true;
}

async function submitSettle() {
  const row = settleRow.value;
  if (!row || row.ledger_id === null || !row.symbol) {
    ElMessage.error("该行缺少账户或标的代码，无法登记回款");
    return;
  }
  if (!settleDate.value) {
    ElMessage.error("请选择回款日");
    return;
  }
  settling.value = true;
  try {
    const res = await settleReverseRepo(row.ledger_id, {
      symbol: row.symbol,
      settle_date: settleDate.value,
      interest: interest.value ?? 0,
      // 多笔未回款时必须点名，否则后端会拒绝（不替用户选回款日）
      transaction_id: selectedLot.value?.id
    });
    ElMessage.success(res.message || "已登记回款");
    settleVisible.value = false;
    emit("settled");
  } catch (e) {
    ElMessage.error(getErrorMessage(e, "登记回款失败"));
  } finally {
    settling.value = false;
  }
}
</script>

<style scoped lang="scss">
.cash-like-dialog-hint {
  margin: 4px 0 0;
  font-size: var(--text-label);
  line-height: 1.4;
  color: var(--text-tertiary-ink);
}

.settle-lots {
  display: flex;
  flex-direction: column;
  gap: 4px;
  align-items: flex-start;
  width: 100%;
}

.settle-lot__date {
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.settle-lot__amount {
  margin-left: 8px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}
</style>
