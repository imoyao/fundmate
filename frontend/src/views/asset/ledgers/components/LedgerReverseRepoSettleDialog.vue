<!--
  LedgerReverseRepoSettleDialog · 账户详情页的逆回购「到期回款」弹窗

  背景：#3087 / D114 的回款端点只在「全面盘点」页（CashLikeTable）接了按钮，
  账户详情页虽然能看到这些孤儿流水，却没有任何办法把它们结清——用户看到的是
  「一堆只有买入、永远卖不掉的逆回购」。本组件把同一条受限写入口接到账户详情页：
  不新建通用流水接口，只调 `POST /api/ledgers/<id>/cash-like/reverse-repo/settle/`。

  口径与盘点页保持一字不差（D114，2026-12-02 修订）：**按笔结清**——同标的多笔买入
  各是一份独立到期的合约，弹窗里必须点名结哪一笔（金额恒等于该笔在途本金，不可拆分）；
  利息单独成行、重复提交由后端「该笔已回款」拒绝。产品由调用方按
  `asset_type === 'reverse_repo' && net_amount > 0 && symbol` 先筛过，这里不再猜。
  弹窗按 `lots`（买入流水）列出每一笔的回购日期与剩余本金，用户先认笔次再确认。
-->
<template>
  <el-dialog
    v-model="visible"
    title="逆回购到期回款"
    :width="'var(--dialog-width-compact)'"
    :close-on-click-modal="false"
    destroy-on-close
  >
    <!-- 日期框 EP 默认 220px、利息框 150px，与「产品」下拉不同宽：单列表单在根上收口（docs §4.1） -->
    <el-form label-width="86px" class="form-controls-full">
      <el-form-item label="产品">
        <el-select
          v-if="rows.length > 1"
          v-model="selectedSymbol"
          placeholder="选择要结清的逆回购"
        >
          <el-option
            v-for="row in rows"
            :key="row.symbol || ''"
            :label="`${row.name}（${row.symbol}）`"
            :value="row.symbol || ''"
          />
        </el-select>
        <span v-else>
          {{ selectedRow?.name }}（{{ selectedRow?.symbol }}）
        </span>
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
        <span v-else class="settle-hint">没有可回款的在途本金</span>
      </el-form-item>
      <el-form-item label="结清本金">
        <span>{{ formatAmount(settlePrincipal) }}</span>
        <p class="settle-hint">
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
        <p class="settle-hint">到期利息单独记一笔收益（不是本金），留空即无</p>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button
        type="primary"
        :loading="submitting"
        :disabled="!selectedRow"
        @click="submit"
      >
        登记回款
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { errorMessageOf } from "@/utils/errorMessage";
import { settleReverseRepo } from "@/api/ledger";
import { formatAmount } from "@/utils/currency";
import type { CashLikeBreakdownRow } from "@/composables/ledger/types";

defineOptions({ name: "LedgerReverseRepoSettleDialog" });

const props = defineProps<{
  modelValue: boolean;
  /** 目标账户 id；缺失时不允许提交（回款行必须挂在账户上） */
  ledgerId?: number;
  /** 可结清的逆回购明细行（调用方已按 D114 判据筛过） */
  rows: CashLikeBreakdownRow[];
  /** 从明细行点进来时预选的产品代码 */
  initialSymbol?: string;
}>();

const emit = defineEmits<{
  "update:modelValue": [visible: boolean];
  /** 已写入（调用方刷新账户概览，否则页面数字停在旧值） */
  settled: [];
}>();

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit("update:modelValue", value)
});

const selectedSymbol = ref("");
const settleDate = ref("");
const interest = ref<number | undefined>(undefined);
const submitting = ref(false);
const selectedLotId = ref<number | undefined>(undefined);

const selectedRow = computed(
  () =>
    props.rows.find(row => row.symbol === selectedSymbol.value) ??
    props.rows[0] ??
    null
);

/** 选中产品里还「在途」的买入合约：同标的多笔各结各的，已回款的不再列 */
const openLots = computed(() =>
  (selectedRow.value?.lots ?? []).filter(lot => lot.outstanding_amount > 0)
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
    selectedLot.value?.outstanding_amount ?? selectedRow.value?.net_amount ?? 0
);

// 换产品时同步默认选中该产品的第一笔未回款，否则单选框空着但本金已显示
watch(selectedSymbol, () => {
  selectedLotId.value = openLots.value[0]?.id;
});

function todayIso(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

// 每次打开都重置表单：上一轮的日期 / 利息不能带进下一笔回款。
watch(
  () => props.modelValue,
  opened => {
    if (!opened) return;
    selectedSymbol.value = props.initialSymbol || props.rows[0]?.symbol || "";
    settleDate.value = todayIso();
    interest.value = undefined;
    // 同一产品重开时 watch(selectedSymbol) 不一定触发，这里显式给默认笔次
    selectedLotId.value = openLots.value[0]?.id;
  }
);

async function submit() {
  const row = selectedRow.value;
  if (!row?.symbol || props.ledgerId == null) {
    ElMessage.error("该行缺少账户或标的代码，无法登记回款");
    return;
  }
  if (!settleDate.value) {
    ElMessage.error("请选择回款日");
    return;
  }
  submitting.value = true;
  try {
    const res = await settleReverseRepo(props.ledgerId, {
      symbol: row.symbol,
      settle_date: settleDate.value,
      interest: interest.value ?? 0,
      // 多笔未回款时必须点名，否则后端会拒绝（不替用户选回款日）
      transaction_id: selectedLot.value?.id
    });
    ElMessage.success(res.message || "已登记回款");
    visible.value = false;
    emit("settled");
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "登记回款失败");
  } finally {
    submitting.value = false;
  }
}
</script>

<style scoped lang="scss">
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

.settle-hint {
  margin: 2px 0 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}
</style>
