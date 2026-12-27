<template>
  <el-form
    ref="formRef"
    :model="form"
    :rules="rules"
    label-width="90px"
    size="large"
    class="flex flex-col gap-5"
  >
    <!-- 账户 + 持仓 -->
    <SellPositionField
      v-model:ledger-id="form.ledger_id"
      v-model:position-id="form.positionId"
      :accounts="availableAccounts"
      :positions="accountPositions"
      :hide-account-select="hideAccountSelect"
      :show-position-select="showPositionSelect"
      :select-key="positionSelectKey"
      @account-change="onAccountChange"
      @position-change="onPositionSelect"
      @go-to-inventory="emit('go-to-inventory')"
    />

    <template v-if="form.positionId">
      <!-- 1. 交易日期 -->
      <el-form-item :label="TRADE_FIELD_LABELS.tradeDate" prop="trade_date">
        <div class="flex items-center gap-3 w-full">
          <!-- 日期框外层自带弹性：DatePicker 是 inheritAttrs:false，写它身上的
               `:class` 落不到 DOM（曾用 `showIsAfter15 ? 'flex-1' : 'w-full'`）。 -->
          <div class="min-w-0 flex-1">
            <el-date-picker
              v-model="form.trade_date"
              type="date"
              style="width: 100%"
              value-format="YYYY-MM-DD"
              :clearable="false"
              :disabled-date="disabledDate"
            />
          </div>
          <TradeSlotSwitch v-if="showIsAfter15" v-model="form.isAfter15" />
        </div>
        <div class="text-xs mt-1" style="color: var(--text-tertiary-ink)">
          <span v-if="form.isAfter15 && selectedPosition?.type === 'fund'">
            15:00后赎回，按下一交易日（T+1）净值计算
          </span>
          <span v-if="selectedPosition?.type === 'fund' && confirmDate">
            · 预计确认日：{{ confirmDate }}
          </span>
        </div>
      </el-form-item>

      <!-- 2. 卖出份额 / 数量 -->
      <SellQuantityField
        v-model:quantity="form.quantity"
        :max="maxQuantity"
        :min="sellMin"
        :type="form.type"
        :step="stepForSecurity"
        :show-qty-hint="showQtyHint"
        :is-odd-lot="isOddLot"
        :placeholder="placeholderText"
        @touched="qtyTouched = true"
      />

      <!-- 3. 卖出价格：基金也显示——LOF 场内成交价常与净值不同，须按交割单手填 -->
      <el-form-item :label="priceMeta.label" prop="price">
        <el-input-number
          v-model="form.price"
          style="width: 100%"
          :controls="false"
          :min="0"
          :precision="priceInput.precision"
          :step="priceInput.step"
        />
        <span class="text-xs text-gray-500 mt-1">{{ priceMeta.hint }}</span>
      </el-form-item>

      <!-- 4. 卖出费用（全品种；基金可查费率，股票/ETF 按券商实收填） -->
      <SellFeeField
        v-model:fee="form.fee"
        :type="form.type"
        @fee-manual-change="onFeeManualChange"
        @open-rate-dialog="openFeeRateDialog"
      />

      <!-- 5. 对应净值（提升视觉层级：净值是基金买入/赎回到账的核心依据，信息层级应与重要性匹配） -->
      <TradeNavPriceRow
        v-if="form.type === 'fund'"
        :price="fetchedNav"
        :nav-date="actualNavDate"
        :fallback-date="form.trade_date"
      />

      <!-- 6. 预估金额 -->
      <el-form-item label="预估金额">
        <el-input :model-value="sellEstimate" class="w-full" readonly disabled>
          <template #append>元</template>
        </el-input>
      </el-form-item>
    </template>

    <!-- 备注 -->
    <el-form-item :label="TRADE_FIELD_LABELS.notes">
      <el-input
        v-model="form.notes"
        type="textarea"
        :rows="2"
        placeholder="补充交易理由（选填）"
      />
    </el-form-item>

    <!-- 资金流向提示 -->
    <div
      class="mt-2 mb-4 p-3 bg-gray-50 rounded-lg text-sm flex items-center gap-2"
      style="color: var(--text-secondary)"
    >
      <IconifyIconOffline icon="ep:info-filled" class="text-gray-400" />
      <span
        >卖出资金将留存在当前账户余额，可用于再投资；如需转出到银行卡，请单独登记银证转账</span
      >
    </div>

    <!-- 费率查询弹窗（根据是否有输入份额动态显示列） -->
    <SellFeeRateDialog
      v-model="feeRateDialogVisible"
      :has-position="!!selectedPosition"
      :max-quantity="maxQuantity"
      :entered-shares="enteredShares"
      :merged-fee-data="mergedFeeData"
      :total-calculated-hold="totalCalculatedHold"
    />
  </el-form>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted, watch } from "vue";
import { ElMessage } from "element-plus";
import type { FormInstance } from "element-plus";
import { validateTradeOrder } from "@/api/positions";
import { usePositionSubmit } from "@/composables/usePositionSubmit";
import { useFormDirtySnapshot } from "@/composables/useFormDirtySnapshot";
import {
  useSecurityPriceRange,
  checkPriceInRange
} from "@/composables/useSecurityPrice";
import { disabledTradeDate } from "@/utils/date";
import { priceInputMeta } from "@/utils/pricePrecision";
import { TRADE_FIELD_LABELS } from "@/constants";
import { IconifyIconOffline } from "@/components/ReIcon";
import TradeSlotSwitch from "@/components/TradeSlotSwitch/index.vue";
import SellPositionField from "./components/SellPositionField.vue";
import SellQuantityField from "./components/SellQuantityField.vue";
import SellFeeField from "./components/SellFeeField.vue";
import SellFeeRateDialog from "./components/SellFeeRateDialog.vue";
import TradeNavPriceRow from "./components/TradeNavPriceRow.vue";
import { defaultSellForm } from "./sellFormModel";
import { buildSellPayload, buildSellPreviewPayload } from "./sellFormPayload";
import { createSellRules } from "./sellFormRules";
import { sellPriceMeta } from "./sellPriceMeta";
import type { LedgerItem } from "@/api/ledger";
import type { Position } from "@/api/types";
import { useSellPositions } from "./composables/useSellPositions";
import { useSellFee } from "./composables/useSellFee";
import { useSellNavSync } from "./composables/useSellNavSync";
import { useSellFormActions } from "./composables/useSellFormActions";
import { useDefaultLedgerSync } from "./composables/useDefaultLedgerSync";

const props = defineProps<{
  ledgers: LedgerItem[];
  hideAccountSelect?: boolean;
  defaultLedgerId?: number | null;
  /** 套利待办「去卖出」的预填持仓 id（应用逻辑在 useSellFormActions.applyPrefill） */
  prefillPositionId?: number | null;
}>();
const emit = defineEmits<{
  (e: "submit-success"): void;
  (e: "close"): void;
  (e: "go-to-inventory"): void;
  (e: "positions-loaded", ledgerIds: number[]): void;
  (e: "go-sync"): void;
}>();

const positionSelectKey = ref(0);
const showPositionSelect = ref(true);
const form = reactive(defaultSellForm());
const formRef = ref<FormInstance>();
const selectedPosition = ref<Position | null>(null);

// 交易日期禁用规则收敛到 utils/date（#1835）
const disabledDate = disabledTradeDate;

// 卖出价位数 / 步进按品种最小报价单位（股票 2 位、可转债·ETF 3 位）。写死 2 位时
// el-input-number 边输边四舍五入，可转债成交价 116.036 会被改成 116.04（#3120）。
const priceInput = computed(() => priceInputMeta(form.type));
// 价格框文案按品类分档（基金是成交价/净值双语义，见 sellPriceMeta）
const priceMeta = computed(() => sellPriceMeta(form.type));

// 账户 → 持仓 → 可卖量 / 步长 / 快捷档位
const {
  qtyTouched,
  availableAccounts,
  currentLedger,
  accountPositions,
  maxQuantity,
  stepForSecurity,
  sellMin,
  placeholderText,
  isOddLot,
  showQtyHint,
  sellEstimate,
  showIsAfter15,
  fetchPositionsByAccount,
  resetPositions
} = useSellPositions({
  getLedgers: () => props.ledgers,
  form,
  selectedPosition,
  onLoaded: ids => emit("positions-loaded", ids)
});

// 股票价格区间（#948）：卖出价校验用，随持仓选择与交易日刷新（统一走 useSecurityPriceRange）
const { priceRange: stockPriceRange } = useSecurityPriceRange(
  computed(() => selectedPosition.value?.symbol),
  computed(() => form.trade_date),
  computed(() => form.type === "stock")
);

const { confirmDate, actualNavDate, fetchedNav, resetTradeDate } =
  useSellNavSync({ form, selectedPosition });

// 赎回费用与费率分布
const {
  feeRateDialogVisible,
  totalCalculatedHold,
  enteredShares,
  mergedFeeData,
  calculateFeeAndRate,
  onFeeManualChange,
  openFeeRateDialog,
  resetFeeState,
  resetFeeManualFlag
} = useSellFee({ form, selectedPosition });

// 未保存离开保护（#1853）：脏状态住在本子组件里（父组件 TransactionDrawer 拿不到），
// 故 expose 出去。快照声明必须在 resetForm 之前——它被 resetForm 调用。
const { markFormClean, isDirty } = useFormDirtySnapshot(() => form);

// 账户切换 / 选持仓
const { clearFormData, onAccountChange, onPositionSelect, applyPrefill } =
  useSellFormActions({
    form,
    formRef,
    selectedPosition,
    accountPositions,
    qtyTouched,
    showPositionSelect,
    positionSelectKey,
    resetTradeDate,
    resetFeeState,
    resetFeeManualFlag,
    calculateFeeAndRate,
    markFormClean,
    prefillPositionId: () => props.prefillPositionId
  });

// 校验规则：份额文案随品类变，价格区间只在股票生效（#948 统一约束）
const rules = createSellRules({
  getType: () => form.type,
  stockPriceRange
});

// ---------- 提交 ----------
async function handleSubmit() {
  const valid = await formRef.value?.validate().catch(() => false);
  if (!valid) return;

  const quantity = form.quantity!;
  const currentHolding = maxQuantity.value;

  const validateRes = await validateTradeOrder({
    symbol: form.symbol,
    market: form.market,
    type: form.type,
    current_hold: currentHolding,
    order_qty: quantity,
    op_type: "sell"
  });
  if (!validateRes.valid) {
    ElMessage.error(validateRes.message);
    return;
  }

  // 股票价格区间校验（#948）：统一走 useSecurityPrice.checkPriceInRange
  const priceErr = checkPriceInRange(
    form.price ?? 0,
    stockPriceRange.value,
    form.type === "stock"
  );
  if (priceErr) {
    ElMessage.error(priceErr);
    return;
  }

  const body = buildSellPayload({
    form,
    accountName: currentLedger.value?.name || "",
    quantity
  });

  // 统一提交层（#933）：修复原空 catch 吞错——失败提示由本层统一弹出
  const { submitPosition } = usePositionSubmit();
  const ok = await submitPosition(body);
  if (ok) {
    emit("submit-success");
  }
}

// 预览用载荷（「本次变更」的数据源）：组装与「缺字段返回 null」都在
// sellFormPayload.buildSellPreviewPayload —— 与提交同源，本层不写第二套判断。
const buildPreviewPayload = () =>
  buildSellPreviewPayload(form, currentLedger.value?.name || "");

function resetForm() {
  Object.assign(form, defaultSellForm());
  selectedPosition.value = null;
  resetPositions();
  resetFeeManualFlag();
  formRef.value?.resetFields();
  positionSelectKey.value++;

  if (props.hideAccountSelect && props.defaultLedgerId) {
    form.ledger_id = props.defaultLedgerId;
  }

  // 脏基线（#1853）：必须先重置、后记快照。反了会把「重置前的值」当基线 ⇒ 立刻变脏，
  // 提交成功后关闭抽屉时被问「确定放弃吗？」。
  markFormClean();
}

// ---------- 监听 ----------
// 价格/数量/交易日期变化：重算费用与费率（与净值回填解耦，避免循环）。
watch(
  [
    () => form.price,
    () => form.quantity,
    () => form.trade_date,
    () => form.isAfter15
  ],
  () => {
    if (!selectedPosition.value) return;
    calculateFeeAndRate();
  }
);

useDefaultLedgerSync({
  ledgerId: () => (props.hideAccountSelect ? props.defaultLedgerId : null),
  apply: id => {
    form.ledger_id = id;
    clearFormData();
  },
  isDirty: () => isDirty.value,
  markClean: markFormClean
});

onMounted(async () => {
  await fetchPositionsByAccount();
  applyPrefill(); // 待办卡预填：列表到了才落，且只应用一次
});

defineExpose({ handleSubmit, resetForm, isDirty, buildPreviewPayload });
</script>

<style scoped>
/* .text-xs 由全局原子类提供，不再本地重复声明 */
:deep(.el-button--primary) {
  height: 40px;
  transition:
    transform 0.15s cubic-bezier(0.34, 1.56, 0.64, 1),
    box-shadow 0.15s;
}

:deep(.el-button--primary:active) {
  box-shadow: none !important;
  transform: translateY(1px);
}

/* 输入框高度：走 #1772 输入基线的高度令牌（本表单是 40px 视觉高度，
   EP 默认 32px）。底色 / 边框 / hover / focus / 圆角已由基线统一，
   原先两条以 `.el-input__wrapper` 为目标的 :deep 块（含一条 `.el-select .el-input__wrapper`
   死规则 —— el-select 树里没有 .el-input__wrapper）即因此删除。 */
.el-form {
  --input-height: 40px;
}

/* 避免校验错误过渡闪烁 */
:deep(.el-form-item__error) {
  transition: none;
}
</style>
