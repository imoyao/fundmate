<template>
  <el-dialog
    :model-value="modelValue"
    title="按账单校准份额"
    :width="'var(--dialog-width-form)'"
    :close-on-click-modal="false"
    append-to-body
    @update:model-value="emit('update:modelValue', $event)"
    @open="initForm"
  >
    <el-form
      ref="formRef"
      :model="form"
      label-width="90px"
      size="large"
      class="flex flex-col gap-4"
      :disabled="saving"
    >
      <div class="calibration-hint">
        当持仓份额与账单对不上（例如被错误清仓成
        0）时，在这里按账单填真实份额与成本，
        系统会写入人工锚点并恢复持有状态。不会改动任何交易流水。
      </div>

      <el-form-item label="份额">
        <el-input-number
          v-model="form.quantity"
          style="width: 100%"
          :controls="false"
          :min="0"
          :precision="4"
          :step="0.0001"
          placeholder="账单上的真实份额"
        />
      </el-form-item>

      <el-form-item label="成本单价">
        <el-input-number
          v-model="form.avgPrice"
          style="width: 100%"
          :controls="false"
          :min="0"
          :precision="priceInput.precision"
          :step="priceInput.step"
          placeholder="元/份"
        />
      </el-form-item>

      <el-form-item label="生效日期">
        <el-date-picker
          v-model="form.snapshotDate"
          type="date"
          style="width: 100%"
          value-format="YYYY-MM-DD"
          placeholder="以哪一天的事实校准"
        />
      </el-form-item>
    </el-form>

    <template #footer>
      <el-button :disabled="saving" @click="emit('update:modelValue', false)">
        取消
      </el-button>
      <el-button type="primary" :loading="saving" @click="handleSubmit">
        校准
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { applyAdjustment } from "@/api/reconciliation";
import { errorMessageOf } from "@/utils/errorMessage";
import { formatDate } from "@/utils/date";
import { priceInputMeta } from "@/utils/pricePrecision";
import type { PositionLike } from "../positionSummaryModel";
import {
  buildCalibrationPayload,
  calibrationConfirmText,
  calibrationSuccessText,
  validateCalibration,
  type ShareCalibrationForm
} from "./shareCalibrationModel";

const props = defineProps<{
  modelValue: boolean;
  position: PositionLike | null;
  ledgerId?: number | null;
}>();
const emit = defineEmits<{
  "update:modelValue": [value: boolean];
  /** 校准成功后通知外层刷新持仓与概览 */
  calibrated: [];
}>();

// 录入位数走统一出口：股票 2 位 / 可转债·ETF 3 位 / 基金净值 4 位，未知按 4 位兜底。
// 写死 precision 会边输边四舍五入，真实成本价会被静默改写（#3120）。
const priceInput = computed(() => priceInputMeta(props.position?.asset_type));

const saving = ref(false);
const form = ref<ShareCalibrationForm>(blankForm());

function blankForm(): ShareCalibrationForm {
  return {
    quantity: null,
    avgPrice: null,
    snapshotDate: formatDate(new Date())
  };
}

function initForm() {
  form.value = blankForm();
}

async function handleSubmit() {
  const errors = validateCalibration(form.value);
  if (errors.length) {
    ElMessage.error(errors.join("；"));
    return;
  }
  const symbol = props.position?.symbol;
  const ledgerId = props.ledgerId;
  if (!symbol) {
    ElMessage.error("缺少标的代码，无法校准");
    return;
  }
  if (!ledgerId) {
    ElMessage.error("缺少账户信息，无法定位持仓");
    return;
  }

  try {
    await ElMessageBox.confirm(
      calibrationConfirmText({
        symbol,
        quantityNow: props.position?.quantity ?? null,
        quantity: Number(form.value.quantity),
        avgPrice: Number(form.value.avgPrice),
        snapshotDate: form.value.snapshotDate
      }),
      "按账单校准份额",
      {
        type: "warning",
        confirmButtonText: "确认校准",
        cancelButtonText: "取消"
      }
    );
  } catch {
    return; // 用户取消
  }

  saving.value = true;
  try {
    const payload = buildCalibrationPayload({
      form: form.value,
      symbol,
      ledgerId,
      today: formatDate(new Date())
    });
    await applyAdjustment(payload);
    emit("update:modelValue", false);
    emit("calibrated");
    ElMessage.success(calibrationSuccessText(Number(form.value.quantity)));
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "校准失败");
  } finally {
    saving.value = false;
  }
}
</script>

<style scoped>
.calibration-hint {
  padding: 10px 12px;
  font-size: 0.85rem;
  line-height: 1.6;
  color: var(--text-secondary);
  background: var(--bg-subtle, var(--el-fill-color-light));
  border-radius: 6px;
}
</style>
