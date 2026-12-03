<template>
  <el-dialog
    :model-value="modelValue"
    :title="plan ? '编辑定投计划' : '新建定投计划'"
    :width="'var(--dialog-width-form)'"
    append-to-body
    @update:model-value="emit('update:modelValue', $event)"
  >
    <!-- .form-controls-full：EP 给日期框写死 220px，而 Tailwind 的 w-* 收在
         @layer 里压不过这些无层样式——统一在表单根收口，见
         docs/design/account-dialog-form.md §4.1；需要窄的行内组合用容器限宽。 -->
    <el-form label-width="88px" class="form-controls-full" @submit.prevent>
      <el-form-item label="标的代码">
        <div class="flex gap-2 w-full">
          <!-- 代码 6~7 字符，固定窄列；名称吃剩余宽度 -->
          <div class="w-40 shrink-0">
            <el-input v-model="form.symbol" placeholder="如 110011" />
          </div>
          <el-input v-model="form.position_name" placeholder="名称（可选）" />
        </div>
      </el-form-item>

      <el-form-item label="资产类型">
        <el-select
          v-model="form.asset_type"
          filterable
          allow-create
          default-first-option
        >
          <el-option
            v-for="opt in ASSET_TYPE_OPTIONS"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
      </el-form-item>

      <el-form-item label="每期金额">
        <el-input v-model="form.amountYuan" placeholder="1000">
          <template #prefix>¥</template>
        </el-input>
        <span
          class="ml-2 text-xs"
          :style="{ color: 'var(--text-tertiary-ink)' }"
        >
          按金额定投；份额以实际成交为准
        </span>
      </el-form-item>

      <el-form-item label="扣款频率">
        <!-- 频率与扣款日是一个复合选择：第一列选频率，第二列选扣款日，
             省掉「先选频率、再在下一行选几号」的两步两控件。 -->
        <el-cascader
          v-model="schedulePath"
          :options="SCHEDULE_OPTIONS"
          :props="{ expandTrigger: 'hover' }"
          popper-class="schedule-cascader-popper"
          filterable
          placeholder="选择扣款周期"
        />
      </el-form-item>

      <el-form-item label="开始日期">
        <el-date-picker
          v-model="form.start_date"
          type="date"
          value-format="YYYY-MM-DD"
          placeholder="首次扣款日"
        />
        <span
          class="ml-2 text-xs"
          :style="{ color: 'var(--text-tertiary-ink)' }"
        >
          留空的扣款日按这一天推算
        </span>
      </el-form-item>

      <el-form-item label="结束日期">
        <el-date-picker
          v-model="form.end_date"
          type="date"
          value-format="YYYY-MM-DD"
          placeholder="长期有效"
          clearable
        />
      </el-form-item>

      <el-form-item label="关联账户">
        <el-select
          v-model="form.ledger_id"
          placeholder="不归属具体账户"
          clearable
          filterable
        >
          <el-option
            v-for="ledger in ledgers"
            :key="ledger.id"
            :label="ledger.name"
            :value="ledger.id"
          />
        </el-select>
      </el-form-item>

      <el-form-item label="备注">
        <el-input
          v-model="form.note"
          type="textarea"
          :rows="2"
          maxlength="500"
          show-word-limit
          placeholder="如：工资到账后自动买（本页只做计划，不自动扣款）"
        />
      </el-form-item>
    </el-form>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" :loading="saving" @click="handleSave">
        保存
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { errorMessageOf } from "@/utils/errorMessage";
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import type { RecurringPlan, RecurringPlanPayload } from "@/api/recurring";
import { createRecurringPlan, updateRecurringPlan } from "@/api/recurring";
import {
  EMPTY_PLAN_FORM,
  SCHEDULE_OPTIONS,
  parseSchedulePath,
  planToForm,
  schedulePathOf,
  validatePlanForm,
  yuanToCents,
  type PlanForm
} from "../recurringModel";

const props = defineProps<{
  modelValue: boolean;
  /** null = 新建；否则为被编辑的计划 */
  plan: RecurringPlan | null;
  ledgers: { id: number; name: string }[];
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "saved"): void;
}>();

const ASSET_TYPE_OPTIONS = [
  { value: "fund", label: "场外基金" },
  { value: "etf", label: "ETF" },
  { value: "stock", label: "股票" },
  { value: "bond", label: "债券/可转债" },
  { value: "cash", label: "现金/货基" }
];

const form = ref<PlanForm>({ ...EMPTY_PLAN_FORM });
const saving = ref(false);

watch(
  () => [props.modelValue, props.plan] as const,
  () => {
    if (!props.modelValue) return;
    form.value = props.plan ? planToForm(props.plan) : { ...EMPTY_PLAN_FORM };
  },
  { immediate: true }
);

/**
 * 「扣款频率」是一个级联路径：选中即同时决定 frequency 与 day_of_period，
 * 所以不再需要 onFrequencyChange 之类的事后清理（不会出现「每周 15」这种组合）。
 */
const schedulePath = computed({
  get: () =>
    schedulePathOf(form.value.frequency, form.value.day_of_period) as string[],
  set: (path: string[] | null) => {
    const parsed = parseSchedulePath(path);
    form.value.frequency = parsed.frequency;
    form.value.day_of_period = parsed.day_of_period;
  }
});

const handleSave = async () => {
  const error = validatePlanForm(form.value);
  if (error) {
    ElMessage.warning(error);
    return;
  }
  const cents = yuanToCents(form.value.amountYuan);
  if (cents === null) {
    ElMessage.warning("每期金额需为正数");
    return;
  }
  const payload: RecurringPlanPayload = {
    symbol: form.value.symbol.trim(),
    position_name: form.value.position_name.trim() || null,
    asset_type: form.value.asset_type || null,
    amount: cents,
    frequency: form.value.frequency,
    day_of_period: form.value.day_of_period ?? null,
    start_date: form.value.start_date,
    end_date: form.value.end_date || null,
    ledger_id: form.value.ledger_id ?? null,
    note: form.value.note.trim() || null
  };

  saving.value = true;
  try {
    if (props.plan) {
      await updateRecurringPlan(props.plan.id, payload);
      ElMessage.success("计划已更新");
    } else {
      await createRecurringPlan(payload);
      ElMessage.success("计划已创建");
    }
    emit("update:modelValue", false);
    emit("saved");
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "保存失败");
  } finally {
    saving.value = false;
  }
};
</script>

<style lang="scss">
/* 级联面板默认只露 5 个选项（EP 把菜单高度写死 204px），每月 29 个选项滚起来太久。
   按 8 行放宽到 288px。popper 被 teleport 到 body，scoped 选择器够不到，故不加 scoped。 */
.schedule-cascader-popper .el-cascader-menu__wrap.el-scrollbar__wrap {
  height: 288px;
}
</style>
