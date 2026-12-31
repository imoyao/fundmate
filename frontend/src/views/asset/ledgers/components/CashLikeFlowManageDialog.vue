<!--
  账外类现金流水逐笔管理（#4261）。

  只管理「未归置」的孤儿货基 / 逆回购流水（`position_id IS NULL` 且
  `covered_position_id IS NULL`）：搜索 / 补录 / 单笔编辑 / 删除。
  已归置流水（#3089）不在本弹窗编辑，须先在对账页撤销归置。
-->
<template>
  <el-dialog
    v-model="visible"
    title="管理类现金流水"
    :width="'var(--dialog-width-wide)'"
    top="6vh"
    destroy-on-close
    @closed="onClosed"
  >
    <div class="flow-toolbar">
      <el-input
        v-model="query.q"
        placeholder="搜索产品名称 / 代码"
        clearable
        class="flow-toolbar__search"
        @keyup.enter="search"
        @clear="search"
      />
      <el-checkbox v-model="query.includeCovered" @change="search">
        包含已归置
      </el-checkbox>
      <el-button size="small" :loading="loading" @click="search">
        搜索
      </el-button>
      <el-button size="small" type="primary" plain @click="openCreate">
        补录流水
      </el-button>
      <span class="flow-toolbar__count">共 {{ total }} 笔</span>
    </div>

    <el-table v-loading="loading" :data="flows" height="420" size="small">
      <el-table-column label="确认日" width="104">
        <template #default="{ row }">
          {{ row.confirm_date || "—" }}
        </template>
      </el-table-column>
      <el-table-column label="产品" min-width="150" show-overflow-tooltip>
        <template #default="{ row }">
          {{ row.position_name || "—" }}
          <span v-if="row.symbol" class="flow-symbol">{{ row.symbol }}</span>
        </template>
      </el-table-column>
      <el-table-column label="类型" width="96">
        <template #default="{ row }">
          {{ typeLabel(row.txn_type) }}
        </template>
      </el-table-column>
      <el-table-column label="金额（元）" width="120" align="right">
        <template #default="{ row }">
          {{ formatAmount(row.amount) }}
        </template>
      </el-table-column>
      <el-table-column label="状态" width="96">
        <template #default="{ row }">
          <el-tag v-if="row.covered" size="small" type="info">已归置</el-tag>
          <el-tag v-else size="small" type="success">账外</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="备注" min-width="120" show-overflow-tooltip>
        <template #default="{ row }">
          {{ row.notes || "—" }}
        </template>
      </el-table-column>
      <el-table-column label="操作" width="120" fixed="right">
        <template #default="{ row }">
          <el-button
            link
            type="primary"
            size="small"
            :disabled="row.covered"
            @click="openEdit(row as CashLikeFlow)"
          >
            编辑
          </el-button>
          <el-button
            link
            type="danger"
            size="small"
            :disabled="row.covered"
            @click="removeFlow(row as CashLikeFlow)"
          >
            删除
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <div v-if="total > perPage" class="flow-pager">
      <el-pagination
        v-model:current-page="page"
        :page-size="perPage"
        :total="total"
        layout="prev, pager, next"
        small
        background
        @current-change="load"
      />
    </div>

    <CashLikeFlowFormDialog
      v-if="ledgerId"
      v-model="formVisible"
      :ledger-id="ledgerId"
      :editing="editingRow"
      @saved="onSaved"
    />
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { formatAmount } from "@/utils/currency";
import { errorMessageOf } from "@/utils/errorMessage";
import {
  deleteCashLikeFlow,
  listCashLikeFlows,
  type CashLikeFlow
} from "@/api/summary";
import CashLikeFlowFormDialog from "./CashLikeFlowFormDialog.vue";

defineOptions({ name: "CashLikeFlowManageDialog" });

const props = defineProps<{
  modelValue: boolean;
  ledgerId?: number | null;
}>();

const emit = defineEmits<{
  "update:modelValue": [visible: boolean];
  saved: [];
}>();

const FLOW_LABELS: Record<string, string> = {
  buy: "买入 / 转入",
  deposit: "存入",
  sell: "卖出 / 转出",
  withdraw: "取出",
  dividend: "分红",
  dividend_cash: "现金分红",
  dividend_tax: "分红代扣税"
};

const visible = computed({
  get: () => props.modelValue,
  set: v => emit("update:modelValue", v)
});

const flows = ref<CashLikeFlow[]>([]);
const total = ref(0);
const loading = ref(false);
const page = ref(1);
const perPage = 50;
const query = reactive({ q: "", includeCovered: false });
const formVisible = ref(false);
const editingRow = ref<CashLikeFlow | null>(null);

function typeLabel(type: string): string {
  return FLOW_LABELS[type] ?? type;
}

async function load() {
  if (props.ledgerId == null) return;
  loading.value = true;
  try {
    const res = await listCashLikeFlows({
      ledger_id: props.ledgerId,
      q: query.q.trim() || undefined,
      include_covered: query.includeCovered,
      page: page.value,
      per_page: perPage
    });
    flows.value = res.data.items;
    total.value = res.data.total;
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "加载类现金流水失败");
  } finally {
    loading.value = false;
  }
}

function search() {
  page.value = 1;
  void load();
}

function openCreate() {
  editingRow.value = null;
  formVisible.value = true;
}

function openEdit(row: CashLikeFlow) {
  editingRow.value = row;
  formVisible.value = true;
}

function onSaved() {
  emit("saved");
  void load();
}

async function removeFlow(row: CashLikeFlow) {
  try {
    await ElMessageBox.confirm(
      `确定删除「${row.position_name || row.id}」这笔流水？`,
      "删除流水",
      { type: "warning" }
    );
  } catch {
    return;
  }
  try {
    await deleteCashLikeFlow(row.id);
    ElMessage.success("已删除");
    emit("saved");
    await load();
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "删除失败");
  }
}

function onClosed() {
  flows.value = [];
  total.value = 0;
  page.value = 1;
  query.q = "";
  query.includeCovered = false;
}

watch(
  () => props.modelValue,
  v => {
    if (v) search();
  }
);
</script>

<style lang="scss" scoped>
.flow-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;

  &__search {
    width: 240px;
  }

  &__count {
    margin-left: auto;
    font-size: var(--text-label);
    color: var(--text-secondary);
  }
}

.flow-symbol {
  margin-left: 6px;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.flow-pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 8px;
}
</style>
