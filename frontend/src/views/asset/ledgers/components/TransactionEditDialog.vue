<template>
  <el-dialog
    :model-value="modelValue"
    title="编辑交易"
    :width="'var(--dialog-width-form)'"
    :before-close="onBeforeClose"
    @update:model-value="val => emit('update:modelValue', val)"
    @open="initForm"
    @close="resetAfterClose"
  >
    <el-form
      ref="formRef"
      :model="form"
      :rules="rules"
      label-width="90px"
      size="large"
      class="flex flex-col gap-4"
      :disabled="saving"
    >
      <!-- 手工编辑提示：作为弹窗内常驻提示，避免保存后弹出警告框干扰用户 -->
      <SoftBanner
        v-if="isManual"
        class="mb-1"
        variant="info"
        icon="ep:info-filled"
      >
        该记录为手工编辑，重新导入时需按新内容对账
      </SoftBanner>

      <!-- 交易类型只读：编辑不允许改类型（改类型等于换一笔账） -->
      <el-form-item label="交易类型">
        <span style="color: var(--text-primary)">{{ txnTypeLabelText }}</span>
      </el-form-item>

      <!-- 分红方式：只对基金 / 货基的 dividend 行开放（后端只认 txn_type='dividend'） -->
      <el-form-item v-if="canEditDividendMode" label="分红方式">
        <SegmentedControl
          :model-value="form.dividend_mode ?? 'cash'"
          :options="dividendModeOptions"
          size="small"
          aria-label="分红方式"
          @change="onDividendModeChange"
        />
        <div
          v-if="isDividendReinvest"
          class="text-xs mt-1"
          style="color: var(--text-tertiary-ink)"
        >
          会新增配对买入流水，并按流水重算持仓份额
        </div>
      </el-form-item>

      <!-- 数量/份额：基金按份额(支持小数)，股票/可转债按股|张(整数) -->
      <el-form-item
        v-if="!isDividendRow || isDividendReinvest"
        :label="isDividendReinvest ? '再投份额' : isFund ? '份额' : '数量'"
        prop="quantity"
      >
        <el-input-number
          v-model="form.quantity"
          style="width: 100%"
          class="w-full"
          :controls="false"
          :min="0"
          :precision="quantityPrecision"
          :step="quantityStep"
        />
        <div class="text-xs mt-1" style="color: var(--text-tertiary-ink)">
          <template v-if="isDividendReinvest"
            >按「分红金额 ÷ 再投净值」自动计算，可手动修改</template
          >
          <template v-else-if="isFund">基金份额，根据金额自动反算</template>
          <template v-else>数量为整数（股 / 张）</template>
        </div>
      </el-form-item>

      <!-- 单价/净值：基金净值只读(4位)，股票价格可编辑(2位)；再投时净值可手填 -->
      <el-form-item
        v-if="!isDividendRow || isDividendReinvest"
        :label="
          isDividendReinvest ? '再投净值(元)' : isFund ? '净值(元)' : '单价(元)'
        "
      >
        <!-- 基金：净值不可编辑（系统派生量），只读展示 + 显式的「重新获取」纠正入口。
             红利再投是例外：再投净值 = 申购价，必须可手填（历史净值可能缺失）。 -->
        <div v-if="isFund && !isDividendReinvest" class="w-full min-w-0">
          <div class="flex items-center gap-2">
            <el-input
              :model-value="
                navLoading
                  ? '加载中...'
                  : form.price != null
                    ? Number(form.price).toFixed(4)
                    : ''
              "
              readonly
              disabled
              class="flex-1 min-w-0"
              :placeholder="navLoading ? '加载中...' : '--'"
            >
              <template #append>元/份</template>
            </el-input>
            <!-- 只读净值的唯一补救：取不到 / 取错了都能自己纠一次（历史 1.0 兜底产物） -->
            <el-button
              link
              type="primary"
              size="small"
              :loading="navRefreshing"
              :disabled="navRefreshing"
              @click="refreshNav()"
            >
              重新获取净值
            </el-button>
          </div>
          <div
            v-if="navHint"
            class="text-xs mt-1"
            style="color: var(--text-tertiary-ink)"
          >
            {{ navHint }}
          </div>
        </div>
        <!-- 证券：单价可编辑，位数按品种最小报价单位（股票 2 位 / 可转债·ETF 3 位）。
             写死 2 位时 el-input-number 边输边四舍五入，可转债 116.036 会变成
             116.04、金额跟着错，且没有提示（issue #3120）。 -->
        <el-input-number
          v-else
          v-model="form.price"
          style="width: 100%"
          class="w-full"
          :controls="false"
          :min="0"
          :precision="priceInput.precision"
          :step="priceInput.step"
          :placeholder="`0.${'0'.repeat(priceInput.precision)}`"
        />
        <div
          v-if="isDividendReinvest"
          class="text-xs mt-1"
          style="color: var(--text-tertiary-ink)"
        >
          <el-button
            link
            type="primary"
            size="small"
            :loading="navRefreshing"
            @click="refreshNav()"
          >
            重新获取净值
          </el-button>
          <span v-if="navHint"> · {{ navHint }}</span>
        </div>
      </el-form-item>

      <!-- 金额：自动计算 = 数量 × 单价（成交毛额，手续费单列），可手动覆盖 -->
      <el-form-item :label="isDividendRow ? '分红金额(元)' : '金额(元)'">
        <el-input-number
          v-model="form.amount"
          style="width: 100%"
          class="w-full"
          :controls="false"
          :min="amountMin"
          :precision="2"
          :step="0.01"
          placeholder="0.00"
        />
        <div class="text-xs mt-1" style="color: var(--text-tertiary-ink)">
          <span v-if="isDividendRow"
            >现金分红不改变份额；红利再投按「金额 ÷ 净值」新增份额</span
          >
          <span v-else-if="isFund"
            >金额为权威数据，份额自动反算，可手动修改</span
          >
          <span v-else
            >自动计算：数量 × 单价（成交毛额，手续费单列），可手动修改</span
          >
        </div>
      </el-form-item>

      <!-- 手续费：2 位小数（标签走全站唯一来源，单位进 placeholder）。
           分红行不显示：现金分红没有手续费，再投的手续费由配对买入行承担。 -->
      <el-form-item v-if="!isDividendRow" :label="TRADE_FIELD_LABELS.fee">
        <el-input-number
          v-model="form.fee"
          style="width: 100%"
          class="w-full"
          :controls="false"
          :min="0"
          :precision="2"
          :step="0.01"
          placeholder="0.00 元"
        />
      </el-form-item>

      <!-- 交易日期 + 15:00前/后（基金） -->
      <el-form-item label="交易日期" prop="trade_date">
        <div class="flex items-center gap-3 w-full">
          <!-- 日期框外层自带弹性：DatePicker 是 inheritAttrs:false，写它身上的
               `class="flex-1"` 落不到 DOM。 -->
          <div class="min-w-0 flex-1">
            <el-date-picker
              v-model="form.trade_date"
              type="date"
              style="width: 100%"
              value-format="YYYY-MM-DD"
              placeholder="选择日期"
              clearable
              :disabled-date="disabledDate"
            />
          </div>
          <TradeSlotSwitch v-if="isFund" v-model="isAfter15" />
        </div>
        <div
          v-if="dateSourceHint"
          class="text-xs mt-1"
          style="color: var(--text-tertiary-ink)"
        >
          {{ dateSourceHint }}
        </div>
      </el-form-item>

      <!-- 确认日期（基金）：按 T+1/T+2 自动推算，推算与实际不符（QDII、假期、
           暂停申赎）可直接修正。联动规则单向：改交易日期会重算确认日；
           手改确认日不回写交易日期。股票/可转债确认日恒等于交易日，不单列。 -->
      <el-form-item v-if="isFund" label="确认日期">
        <!-- 这里必须 w-full 而不是 flex-1：`el-form-item__content` 是 flex + wrap，
             下面的说明文字是它的**兄弟** flex 项。写 flex-1（flex:1 1 0%）时
             基准宽度是 0，日期框会被说明文字挤成一条竖缝；写 w-full 才让日期框
             独占一行、说明文字自然折到下一行（与 份额 / 金额 等字段一致）。 -->
        <div class="w-full min-w-0">
          <el-date-picker
            v-model="form.confirm_date"
            type="date"
            style="width: 100%"
            value-format="YYYY-MM-DD"
            placeholder="选择日期"
            clearable
            :disabled-date="disabledDate"
          />
        </div>
        <div class="text-xs mt-1" style="color: var(--text-tertiary-ink)">
          {{ confirmDateHint }}
        </div>
      </el-form-item>

      <!-- 备注 -->
      <el-form-item label="备注">
        <el-input
          v-model="form.notes"
          type="textarea"
          :rows="2"
          placeholder="选填"
          style="width: 100%"
        />
      </el-form-item>
    </el-form>

    <template #footer>
      <!-- 取消也走守卫：`before-close` 只拦关闭按钮 / ESC / 点遮罩，程序化 close 走不到它（#1835） -->
      <el-button :disabled="saving" @click="requestClose">取消</el-button>
      <el-button type="primary" :loading="saving" @click="handleSave"
        >保存</el-button
      >
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
// 编辑交易弹窗。#980 拆分后本文件只剩「视图 + 接线」：
// 联动与保存逻辑在 transactionEdit/useTransactionEditForm.ts，
// 纯口径（反算 / 类型兜底 / 快照）在 transactionEdit/transactionEditModel.ts。
import type { TxnRecordLike } from "./transactionEdit/transactionEditModel";
import TradeSlotSwitch from "@/components/TradeSlotSwitch/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import SoftBanner from "@/components/SoftBanner/index.vue";
import { TRADE_FIELD_LABELS } from "@/constants";
import { useTransactionEditForm } from "./transactionEdit/useTransactionEditForm";

const props = defineProps<{
  modelValue: boolean;
  transaction: TxnRecordLike | null;
  assetType?: string;
  /** 基金代码（用于自动拉取净值，可从 positionData 或交易记录获取） */
  symbol?: string;
}>();

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
  saved: [data: TxnRecordLike];
}>();

const {
  saving,
  formRef,
  form,
  isAfter15,
  confirmDateHint,
  navRefreshing,
  navHint,
  refreshNav,
  navLoading,
  isManual,
  isFund,
  txnTypeLabelText,
  isDividendRow,
  isDividendReinvest,
  canEditDividendMode,
  dividendModeOptions,
  onDividendModeChange,
  dateSourceHint,
  quantityPrecision,
  quantityStep,
  priceInput,
  amountMin,
  disabledDate,
  rules,
  initForm,
  resetAfterClose,
  onBeforeClose,
  requestClose,
  handleSave
} = useTransactionEditForm({
  transaction: () => props.transaction ?? {},
  symbol: () => props.symbol,
  assetTypeOverride: () => props.assetType,
  onSaved: data => emit("saved", data as TxnRecordLike),
  onClose: () => emit("update:modelValue", false)
});
</script>

<style scoped>
.text-xs {
  font-size: 0.75rem;
}

/* 去掉 el-form-item 默认 margin-bottom，间距统一由 gap-4 控制 */
:deep(.el-form-item) {
  margin-bottom: 0;
}

/* 输入框 / 数字输入 / 日期选择器：视觉全部走 element-plus.scss 的
   「输入基线（#1772）」（底色、边框三态、圆角、焦点环），本文件不再
   用 :deep 覆盖 wrapper / textarea 内层的同一件事。
   本表单（size=large）的控件高度是 40px，用高度令牌表达。 */
.el-form {
  --input-height: 40px;
}

/* 数字输入左对齐已由 element-plus.scss「数字输入对齐基线」全局接管
   （.el-input-number.is-without-controls），此处不再重复 :deep 覆盖
   （同一件事只允许一份实现，2026-11-12 收敛）。 */

/* 日期选择器：强制 100% 宽度，与数字输入框等宽（高度由上面的高度令牌接管） */
:deep(.el-date-editor.el-input) {
  width: 100% !important;
}

/* 主按钮物理反馈 */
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

/* 校验错误样式 */
:deep(.el-form-item__error) {
  padding-top: 2px;
  font-size: 0.75rem;

  /* `--el-color-danger` 是 Element Plus 默认 #f56c6c（对白底 2.90:1，不达 AA）→ 用本项目语义危险色（4.74:1） */
  color: var(--color-danger);
  transition: none;
}
</style>
