<!--
  BankWealthSettleDialog · 银行理财到期结清（#3407 / D114 口径）

  本金与收益分成两条流水（收益可为负——破净产品真实存在），持仓不删行、改打 cleared。
  默认值从持仓当前市值带出，用户以银行对账单为准可改；重复提交由后端 400 拒绝。
-->
<template>
  <el-dialog
    :model-value="visible"
    title="登记结清"
    :width="'var(--dialog-width-compact)'"
    :close-on-click-modal="false"
    destroy-on-close
    append-to-body
    @update:model-value="emit('update:visible', $event)"
  >
    <p v-if="position" class="settle-product">
      {{ position.name || position.symbol }}
      <span v-if="position.symbol && position.name"
        >（{{ position.symbol }}）</span
      >
    </p>
    <el-form label-width="88px" @submit.prevent>
      <el-form-item label="结清日期">
        <el-date-picker
          v-model="form.settle_date"
          type="date"
          value-format="YYYY-MM-DD"
          placeholder="选择结清日"
          style="width: 100%"
        />
      </el-form-item>
      <el-form-item label="回收本金">
        <el-input-number
          v-model="form.principal"
          :controls="false"
          :precision="2"
          :min="0"
          style="width: 100%"
        />
      </el-form-item>
      <el-form-item label="收益">
        <el-input-number
          v-model="form.gain"
          :controls="false"
          :precision="2"
          style="width: 100%"
        />
        <div class="settle-hint">亏损填负数</div>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:visible', false)">取消</el-button>
      <el-button type="primary" :loading="saving" @click="submit">
        确认结清
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { settleBankWealthPosition } from "@/api/positions";
import { errorMessageOf } from "@/utils/errorMessage";
import { formatDate } from "@/utils/date";

defineOptions({ name: "BankWealthSettleDialog" });

const props = withDefaults(
  defineProps<{
    visible: boolean;
    position?: {
      id: number;
      name?: string | null;
      symbol?: string | null;
      market_value_override?: number | null;
    } | null;
  }>(),
  { position: null }
);

const emit = defineEmits<{
  (e: "update:visible", value: boolean): void;
  (e: "settled"): void;
}>();

const saving = ref(false);
const form = reactive({
  settle_date: formatDate(new Date()),
  principal: 0,
  gain: 0
});

watch(
  () => [props.visible, props.position] as const,
  ([visible, position]) => {
    if (!visible || !position) return;
    form.settle_date = formatDate(new Date());
    form.principal = Number(position.market_value_override ?? 0);
    form.gain = 0;
  },
  { immediate: true }
);

async function submit() {
  if (!props.position) return;
  if (!form.settle_date) {
    ElMessage.warning("请选择结清日期");
    return;
  }
  if (!form.principal || form.principal <= 0) {
    ElMessage.warning("回收本金必须大于 0");
    return;
  }
  saving.value = true;
  try {
    const res = await settleBankWealthPosition(props.position.id, {
      settle_date: form.settle_date,
      principal: form.principal,
      gain: form.gain || 0
    });
    ElMessage.success(res.message || "已登记结清");
    emit("update:visible", false);
    emit("settled");
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "结清失败");
  } finally {
    saving.value = false;
  }
}
</script>

<style scoped>
.settle-product {
  margin: 0 0 12px;
  font-weight: 600;
  color: var(--text-primary);
}

.settle-hint {
  margin-top: 4px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
