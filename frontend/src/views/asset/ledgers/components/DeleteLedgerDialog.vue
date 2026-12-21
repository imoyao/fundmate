<template>
  <el-dialog
    :model-value="visible"
    title="删除账户"
    :width="'var(--dialog-width-confirm)'"
    destroy-on-close
    @update:model-value="emit('update:visible', $event)"
  >
    <p class="mb-4" :style="{ color: 'var(--text-primary)' }">
      确定删除账户「<strong>{{ ledgerName }}</strong
      >」吗？
    </p>
    <el-checkbox v-model="deletePositions" class="mb-2">
      同时删除该账户下的全部持仓（共 {{ positionCount }} 项）
    </el-checkbox>
    <p class="text-xs" :style="{ color: 'var(--text-tertiary-ink)' }">
      不勾选时无法删除：账户仍持有持仓或资产时会被拒绝。请先迁移持仓/资产，或勾选上方「同时删除」（勾选后持仓与交易记录将一并删除，此操作不可恢复）。
    </p>
    <template #footer>
      <el-button @click="emit('update:visible', false)">取消</el-button>
      <!-- #3861：按钮带具体动作与范围（勾选连删持仓时写明条数），不用泛化动词 -->
      <el-button type="danger" :loading="loading" @click="handleConfirm">
        {{
          deletePositions ? `删除账户及 ${positionCount} 项持仓` : "删除账户"
        }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { errorMessageOf } from "@/utils/errorMessage";
import { ref, watch } from "vue";
import { deleteLedgerWithOptions } from "@/api/ledger";
import { ElMessage } from "element-plus";

const props = defineProps<{
  visible: boolean;
  ledgerId: number;
  ledgerName: string;
  positionCount: number;
}>();

const emit = defineEmits<{
  "update:visible": [value: boolean];
  deleted: [];
}>();

const deletePositions = ref(false);
const loading = ref(false);

// 每次弹窗打开时重置状态
watch(
  () => props.visible,
  val => {
    if (val) {
      deletePositions.value = false;
      loading.value = false;
    }
  }
);

async function handleConfirm() {
  loading.value = true;
  try {
    await deleteLedgerWithOptions(props.ledgerId, deletePositions.value);
    ElMessage.success("账户已删除");
    emit("update:visible", false);
    emit("deleted");
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "删除失败");
  } finally {
    loading.value = false;
  }
}
</script>
