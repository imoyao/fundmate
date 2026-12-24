<template>
  <el-dialog
    class="recon-dialog"
    :model-value="modelValue"
    :title="dialogTitle"
    :width="'var(--dialog-width-form)'"
    append-to-body
    @update:model-value="emit('update:modelValue', $event)"
  >
    <DanglingRefFixResult
      v-if="result"
      :result="result"
      :undone="undone"
      :undoing="undoing"
      @undo="undo"
    />
    <template v-else>
      <p class="dfd-lead">
        这些交易找不到对应的持仓记录。先选好它应该归到哪笔持仓、看清改动预览，
        确认后才写入；写错了可以凭日志编号撤销。
      </p>
      <el-form label-width="110px" size="default">
        <el-form-item label="归到哪笔持仓">
          <!-- 候选持仓现在带名称（`DanglingRefPosition.name`，来自 positions.name）：
               下拉按「名称（代码）· 份额 · 状态」显示，代码只作括注，与卡片 / 抽屉同口径。 -->
          <el-select
            v-model="selectedPositionId"
            placeholder="从候选持仓中选择"
            style="width: 100%"
            @change="onTargetChange"
          >
            <el-option
              v-for="c in group?.candidates ?? []"
              :key="c.id"
              :label="`#${c.id} ${reconGroupTitle(c.symbol, c.name)}（${reconSymbolCode(c.symbol)}）· ${c.quantity} 份 · ${c.ownership_status}`"
              :value="c.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="原因（选填）">
          <el-input v-model="reason" placeholder="例如：按交割单核对后补上" />
        </el-form-item>
        <el-form-item label="份额">
          <el-checkbox v-model="recompute">
            按流水重算份额（推荐）
          </el-checkbox>
          <span class="dfd-hint">
            同一事务内按全部流水重算；若会把有份额的持仓算到
            0，整批拒绝，不会写脏数据。
          </span>
        </el-form-item>
      </el-form>
      <p v-if="!recompute" class="dfd-warn">
        本次只改交易的归属，不会改动持仓份额。补完后份额会与流水不自洽，需要另外到持仓页手动重算。
      </p>
      <DanglingRefPreviewPanel
        :preview="preview"
        :previewing="previewing"
        :can-preview="selectedPositionId != null"
        @preview="runPreview"
      />
    </template>
    <template #footer>
      <span v-if="!result && blockReason" class="dfd-block">{{
        blockReason
      }}</span>
      <el-button @click="emit('update:modelValue', false)">{{
        result ? "关闭" : "取消"
      }}</el-button>
      <el-button
        v-if="!result"
        type="primary"
        :disabled="!canSubmit"
        :loading="submitting"
        @click="submit"
      >
        确认补上
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { errorMessageOf } from "@/utils/errorMessage";
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import {
  previewDanglingRefReattach,
  reattachDanglingRefs,
  undoDanglingRefReattach,
  type DanglingRefGroup,
  type DanglingRefPreview,
  type DanglingRefReattachResult
} from "@/api/reconciliation";
import {
  canSubmitReattach,
  submitBlockReason
} from "../utils/danglingRefFixGuard";
import { reconGroupTitle, reconSymbolCode } from "../utils/reconDisplay";
import DanglingRefPreviewPanel from "./DanglingRefPreviewPanel.vue";
import DanglingRefFixResult from "./DanglingRefFixResult.vue";

/** 悬空引用修复向导（#2866）：预览 → 确认回补 → 凭 log_id 撤销，未展示预览不许写。 */
const props = defineProps<{
  modelValue: boolean;
  group: DanglingRefGroup | null;
}>();
const emit = defineEmits<{
  "update:modelValue": [value: boolean];
  submitted: [];
}>();

// 标题一律 reconGroupTitle（名称优先，代码兜底）；整组缺失才说「数据缺失」
const dialogTitle = computed(() => {
  const subject = props.group
    ? reconGroupTitle(props.group.symbol, props.group.display_name)
    : "数据缺失";
  return `补上关联 · ${subject}`;
});

const selectedPositionId = ref<number | null>(null);
const reason = ref("");
/** #3384：默认连份额一起修。取消勾选退回「只改归属」的旧行为，份额会留在错值上。 */
const recompute = ref(true);
const preview = ref<DanglingRefPreview | null>(null);
const previewing = ref(false);
const submitting = ref(false);
const result = ref<DanglingRefReattachResult | null>(null);
const undoing = ref(false);
const undone = ref(false);
const transactionIds = computed(() =>
  (props.group?.transactions ?? []).map(t => t.id)
);
const guardInput = computed(() => ({
  preview: preview.value,
  targetSelected: selectedPositionId.value != null,
  previewing: previewing.value,
  submitting: submitting.value
}));
const blockReason = computed(() => submitBlockReason(guardInput.value));
const canSubmit = computed(() => canSubmitReattach(guardInput.value));

/** 每次打开都从干净状态开始，避免上一次的预览/结果被复用到另一组 */
watch(
  () => props.modelValue,
  open => {
    if (!open) return;
    selectedPositionId.value = null;
    reason.value = "";
    recompute.value = true;
    preview.value = null;
    previewing.value = false;
    submitting.value = false;
    result.value = null;
    undoing.value = false;
    undone.value = false;
  }
);
/** 换目标持仓即作废旧预览，绝不拿 A 持仓的份额预估去提交 B 持仓 */
function onTargetChange(): void {
  preview.value = null;
}
async function runPreview(): Promise<void> {
  if (selectedPositionId.value == null || !props.group) return;
  previewing.value = true;
  preview.value = null;
  try {
    const res = await previewDanglingRefReattach({
      transaction_ids: transactionIds.value,
      target_position_id: selectedPositionId.value
    });
    preview.value = res.data ?? null;
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "预览失败");
  } finally {
    previewing.value = false;
  }
}
async function submit(): Promise<void> {
  // 纵深防御：后端会硬校验 symbol / 目标持仓，前端也不许把不可回补的组提交出去
  if (
    !canSubmit.value ||
    selectedPositionId.value == null ||
    !props.group?.fixable
  )
    return;
  submitting.value = true;
  try {
    const res = await reattachDanglingRefs({
      transaction_ids: transactionIds.value,
      target_position_id: selectedPositionId.value,
      reason: reason.value || undefined,
      recompute: recompute.value
    });
    result.value = res.data ?? null;
    ElMessage.success(
      result.value?.recompute ? "已补上关联并按流水重算份额" : "已补上关联"
    );
    emit("submitted");
  } catch (e) {
    const msg = errorMessageOf(e) || "补上关联失败";
    // 重算被闸门拒绝（多半缺买入腿）时给出可操作退路，不让用户卡在同一句报错上
    ElMessage.error(
      recompute.value
        ? `${msg}。可取消勾选「按流水重算份额」后只补归属，再到持仓页核对。`
        : msg
    );
  } finally {
    submitting.value = false;
  }
}
async function undo(): Promise<void> {
  if (!result.value) return;
  undoing.value = true;
  try {
    await undoDanglingRefReattach(result.value.log_id);
    undone.value = true;
    ElMessage.success("已撤销本次处理");
    emit("submitted");
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "撤销失败");
  } finally {
    undoing.value = false;
  }
}
</script>

<style scoped>
.dfd-lead {
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.dfd-warn {
  padding: 8px 10px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--color-danger-ink);
  background: color-mix(in srgb, var(--color-danger-ink) 10%, transparent);
  border-radius: var(--radius-sm);
}

.dfd-hint {
  margin-left: 10px;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

.dfd-block {
  margin-right: auto;
  font-size: var(--text-label);
  color: var(--color-warning-ink);
}
</style>
