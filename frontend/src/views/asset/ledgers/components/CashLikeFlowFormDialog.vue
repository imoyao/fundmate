<!--
  补录 / 编辑单笔账外类现金流水（#4261）。

  嵌套在 `CashLikeFlowManageDialog` 内，必须 `append-to-body`：父弹窗的
  dimmed/opacity 会沿祖先链相乘，留在容器内的子弹窗会被一起半透明。
-->
<template>
  <el-dialog
    v-model="visible"
    :title="editing ? '编辑流水' : '补录流水'"
    :width="'var(--dialog-width-form)'"
    append-to-body
    destroy-on-close
    :before-close="beforeClose"
  >
    <el-form label-width="96px" class="form-controls-full">
      <el-form-item v-if="!editing" label="资产类型">
        <el-select v-model="form.asset_type" class="full-width">
          <el-option label="货币基金" value="money_fund" />
          <el-option label="逆回购" value="reverse_repo" />
        </el-select>
      </el-form-item>
      <el-form-item label="流水类型">
        <el-select v-model="form.txn_type" class="full-width">
          <el-option
            v-for="k in FLOW_KINDS"
            :key="k.value"
            :label="k.label"
            :value="k.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="产品名称" required>
        <el-input
          v-model="form.position_name"
          maxlength="100"
          placeholder="如 余额宝 / GC001"
        />
      </el-form-item>
      <el-form-item label="代码">
        <el-input v-model="form.symbol" maxlength="30" placeholder="选填" />
      </el-form-item>
      <el-form-item label="金额（元）" required>
        <el-input-number
          v-model="form.amount"
          :precision="2"
          :step="100"
          :min="0.01"
        />
      </el-form-item>
      <el-form-item label="确认日" required>
        <el-date-picker
          v-model="form.confirm_date"
          type="date"
          value-format="YYYY-MM-DD"
          placeholder="选择确认日"
        />
      </el-form-item>
      <el-form-item label="交易日">
        <el-date-picker
          v-model="form.trade_date"
          type="date"
          value-format="YYYY-MM-DD"
          clearable
          placeholder="选填"
        />
      </el-form-item>
      <el-form-item label="备注">
        <el-input
          v-model="form.notes"
          type="textarea"
          :rows="2"
          maxlength="200"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="requestClose">取消</el-button>
      <el-button type="primary" :loading="saving" @click="save">
        保存
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { errorMessageOf } from "@/utils/errorMessage";
import {
  createCashLikeFlow,
  updateCashLikeFlow,
  type CashLikeFlow
} from "@/api/summary";

defineOptions({ name: "CashLikeFlowFormDialog" });

const props = defineProps<{
  modelValue: boolean;
  ledgerId: number;
  editing: CashLikeFlow | null;
}>();

const emit = defineEmits<{
  "update:modelValue": [visible: boolean];
  saved: [];
}>();

const FLOW_KINDS = [
  { value: "buy", label: "买入 / 转入" },
  { value: "deposit", label: "存入" },
  { value: "sell", label: "卖出 / 转出" },
  { value: "withdraw", label: "取出" },
  { value: "dividend", label: "分红" },
  { value: "dividend_cash", label: "现金分红" },
  { value: "dividend_tax", label: "分红代扣税" }
];

const visible = computed({
  get: () => props.modelValue,
  set: v => emit("update:modelValue", v)
});

const saving = ref(false);
const form = reactive({
  asset_type: "money_fund",
  txn_type: "buy",
  position_name: "",
  symbol: "",
  amount: 0,
  confirm_date: "",
  trade_date: "",
  notes: ""
});
let formSnapshot = "";

function fillForm() {
  const row = props.editing;
  form.asset_type = row?.asset_type ?? "money_fund";
  form.txn_type = row?.txn_type ?? "buy";
  form.position_name = row?.position_name ?? "";
  form.symbol = row?.symbol ?? "";
  form.amount = row?.amount ?? 0;
  form.confirm_date = row?.confirm_date ?? "";
  form.trade_date = row?.trade_date ?? "";
  form.notes = row?.notes ?? "";
  formSnapshot = JSON.stringify(form);
}

watch(
  () => props.modelValue,
  v => {
    if (v) fillForm();
  }
);

function isDirty(): boolean {
  return visible.value && JSON.stringify(form) !== formSnapshot;
}

function closeForm() {
  visible.value = false;
}

function requestClose() {
  if (!isDirty()) {
    closeForm();
    return;
  }
  ElMessageBox.confirm("表单有未保存的改动，确定关闭？", "提示", {
    type: "warning"
  })
    .then(closeForm)
    .catch(() => {});
}

function beforeClose(done: () => void) {
  if (!isDirty()) {
    done();
    return;
  }
  ElMessageBox.confirm("表单有未保存的改动，确定关闭？", "提示", {
    type: "warning"
  })
    .then(() => done())
    .catch(() => {});
}

function validate(): boolean {
  if (!form.position_name.trim()) {
    ElMessage.warning("请填写产品名称");
    return false;
  }
  if (!form.confirm_date) {
    ElMessage.warning("请选择确认日");
    return false;
  }
  if (!(form.amount > 0)) {
    ElMessage.warning("金额须大于 0");
    return false;
  }
  return true;
}

async function save() {
  if (!validate()) return;
  saving.value = true;
  const name = form.position_name.trim();
  try {
    if (props.editing) {
      await updateCashLikeFlow(props.editing.id, {
        amount: form.amount,
        confirm_date: form.confirm_date,
        trade_date: form.trade_date || undefined,
        position_name: name,
        symbol: form.symbol.trim() || undefined,
        txn_type: form.txn_type,
        notes: form.notes
      });
      ElMessage.success("已保存");
    } else {
      await createCashLikeFlow({
        ledger_id: props.ledgerId,
        asset_type: form.asset_type,
        kind: form.txn_type,
        position_name: name,
        symbol: form.symbol.trim() || undefined,
        amount: form.amount,
        confirm_date: form.confirm_date,
        trade_date: form.trade_date || undefined,
        notes: form.notes || undefined
      });
      ElMessage.success("已补录");
    }
    formSnapshot = JSON.stringify(form);
    visible.value = false;
    emit("saved");
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "保存失败");
  } finally {
    saving.value = false;
  }
}
</script>

<style lang="scss" scoped>
.full-width {
  width: 100%;
}
</style>
