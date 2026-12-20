<template>
  <el-dialog
    :model-value="modelValue"
    title="批量记为已清仓"
    width="var(--dialog-width-form)"
    append-to-body
    @update:model-value="close"
  >
    <div class="dscb-body">
      <div v-if="result" class="dscb-done">
        <p class="dscb-done__title">
          已将 {{ result.settled.length }} 组记为已清仓
        </p>
        <p>共保留 {{ settledTxnCount }} 条交易在账本里</p>
        <p v-if="result.skipped.length" class="dscb-done__skip">
          另有 {{ reconCount(result.skipped.length, "组") }}未处理：{{
            skipSummary
          }}
        </p>
        <p v-if="undoSkippedNote" class="dscb-done__skip">
          {{ undoSkippedNote }}
        </p>
        <el-button
          v-if="!undone && !undoSkippedNote"
          type="danger"
          plain
          :loading="undoing"
          @click="undo"
        >
          撤销这次处理
        </el-button>
        <p v-else-if="undone" class="dscb-done__undone">这次处理已撤销</p>
      </div>
      <template v-else>
        <p v-if="previewing" class="dscb-loading">
          正在核对这些交易，生成预览…
        </p>
        <template v-else-if="preview">
          <p class="dscb-intro">
            买卖已经了结（或早期买入没记份额）的组，会各补一条「已清仓」记录（份额为
            0），把交易明细和成本凭证留在账本里；不会删除任何交易。
          </p>
          <div class="dscb-facts">
            <p>
              将处理 {{ reconCount(preview.settleable_count, "组") }} · 保留
              {{ reconCount(preview.attach_count) }} 条交易
            </p>
            <p v-if="ledgerSummary">涉及账本：{{ ledgerSummary }}</p>
            <p v-if="preview.blocked_count" class="dscb-facts__block">
              另有
              {{ reconCount(preview.blocked_count, "组") }}
              暂不能这样处理（仍会保留在列表里）：{{ blockSummary }}
            </p>
          </div>
          <el-form label-width="90px" size="default">
            <el-form-item label="备注（选填）">
              <el-input
                v-model="reason"
                placeholder="例如：旧导入没记份额，核实已清仓"
              />
            </el-form-item>
          </el-form>
        </template>
        <p v-else-if="previewError" class="dscb-block">{{ previewError }}</p>
      </template>
    </div>
    <template #footer>
      <span v-if="!result && blockNote" class="dscb-footer__block">{{
        blockNote
      }}</span>
      <el-button @click="close(false)">{{
        result ? "关闭" : "取消"
      }}</el-button>
      <el-tooltip
        v-if="!result"
        :content="blockNote || '可以提交'"
        :disabled="canSubmit"
        placement="top"
      >
        <span class="dscb-footer__submit">
          <el-button
            type="primary"
            :disabled="!canSubmit"
            :loading="submitting"
            @click="submit"
          >
            确认处理 {{ preview ? preview.settleable_count : 0 }} 组
          </el-button>
        </span>
      </el-tooltip>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, toRef, watch } from "vue";
import { ElMessage } from "element-plus";
import { errorMessageOf } from "@/utils/errorMessage";
import {
  previewSettleClearedBatch,
  settleClearedUnownedBatch,
  undoSettleClearedBatch,
  type SettleClearedBatchPreview,
  type SettleClearedBatchResult,
  type SettleClearedBatchUndoResult
} from "@/api/reconciliation";
import { useNestedDialog } from "../composables/useNestedDialog";
import { reconCount, reconLedgerName } from "../utils/reconDisplay";

/**
 * 无归属组的批量出口：一次把多组「记为已清仓」。
 *
 * 与批量重建同一边界：不新增写路径，后端逐组跑同一份 plan、每组一条审计日志；
 * 不符合条件的组跳过并给出后端原话原因，不静默消失。
 */
const props = defineProps<{ modelValue: boolean }>();
const emit = defineEmits<{
  "update:modelValue": [value: boolean];
  settled: [];
}>();

const preview = ref<SettleClearedBatchPreview | null>(null);
const previewing = ref(false);
const previewError = ref("");
const reason = ref("");
const submitting = ref(false);
const result = ref<SettleClearedBatchResult | null>(null);
const undoing = ref(false);
const undone = ref(false);
const undoResult = ref<SettleClearedBatchUndoResult | null>(null);

useNestedDialog(toRef(props, "modelValue"));

const submitGroups = computed(() =>
  (preview.value?.groups ?? [])
    .filter(g => g.settleable)
    .map(g => g.transaction_ids)
);

const ledgerSummary = computed(() => {
  const names = (preview.value?.groups ?? [])
    .filter(g => g.settleable)
    .map(g => reconLedgerName(g.ledger_name));
  const uniq = [...new Set(names.filter(Boolean))];
  if (uniq.length <= 3) return uniq.join("、");
  return `${uniq.slice(0, 3).join("、")} 等 ${uniq.length} 个`;
});

function reasonSummary(
  rows: Array<{ reason?: string | null; block_reason?: string | null }>
): string {
  const counts = new Map<string, number>();
  for (const row of rows) {
    const text = (row.reason ?? row.block_reason ?? "").trim();
    if (!text) continue;
    counts.set(text, (counts.get(text) ?? 0) + 1);
  }
  return [...counts.entries()]
    .map(([text, n]) => (n > 1 ? `${text}（${n} 组）` : text))
    .join("；");
}

const blockSummary = computed(() =>
  reasonSummary(
    (preview.value?.groups ?? [])
      .filter(g => !g.settleable)
      .map(g => ({ block_reason: g.block_reason }))
  )
);

const skipSummary = computed(() => reasonSummary(result.value?.skipped ?? []));

const settledTxnCount = computed(() =>
  (result.value?.settled ?? []).reduce((sum, row) => sum + row.txn_count, 0)
);

const undoSkippedNote = computed(() => {
  const skipped = undoResult.value?.skipped ?? 0;
  if (!skipped) return "";
  const first = undoResult.value?.results?.find(r => r.skip_reason);
  return (
    first?.skip_reason ||
    `${reconCount(skipped, "组")}在处理后已被改动，本次保持现状`
  );
});

const blockNote = computed(() => {
  if (previewing.value) return "正在生成预览";
  if (previewError.value) return previewError.value;
  if (!preview.value) return "";
  if (!preview.value.settleable_count) return "这轮扫描没有可记为已清仓的组";
  return "";
});

const canSubmit = computed(
  () =>
    !!preview.value?.settleable_count &&
    !previewing.value &&
    !previewError.value &&
    submitGroups.value.length > 0
);

watch(
  () => props.modelValue,
  open => {
    if (!open) return;
    preview.value = null;
    previewError.value = "";
    reason.value = "";
    submitting.value = false;
    result.value = null;
    undoing.value = false;
    undone.value = false;
    undoResult.value = null;
    void runPreview();
  }
);

async function runPreview(): Promise<void> {
  previewing.value = true;
  try {
    const res = await previewSettleClearedBatch();
    preview.value = res.data ?? null;
    if (!res.data) previewError.value = "预览没有返回数据";
  } catch (e) {
    previewError.value = errorMessageOf(e) || "预览失败";
  } finally {
    previewing.value = false;
  }
}

async function submit(): Promise<void> {
  if (!canSubmit.value) return;
  submitting.value = true;
  try {
    const res = await settleClearedUnownedBatch({
      groups: submitGroups.value,
      reason: reason.value || undefined,
      confirm: true
    });
    result.value = res.data ?? null;
    if (!res.data) {
      ElMessage.error("处理没有返回结果");
      return;
    }
    ElMessage.success(`已将 ${res.data.settled.length} 组记为已清仓`);
    emit("settled");
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "批量处理失败");
  } finally {
    submitting.value = false;
  }
}

async function undo(): Promise<void> {
  const logIds = result.value?.log_ids ?? [];
  if (!logIds.length) return;
  undoing.value = true;
  try {
    const res = await undoSettleClearedBatch(logIds);
    undoResult.value = res.data ?? null;
    if (res.data?.skipped) {
      ElMessage.warning(undoSkippedNote.value || "部分处理未能撤销");
      emit("settled");
      return;
    }
    undone.value = true;
    ElMessage.success("这次处理已撤销");
    emit("settled");
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "撤销失败");
  } finally {
    undoing.value = false;
  }
}

function close(value: boolean): void {
  emit("update:modelValue", value);
}
</script>

<style scoped>
.dscb-loading {
  margin: 4px 0 12px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.dscb-intro {
  margin: 0 0 8px;
  font-size: var(--text-body);
  line-height: 1.6;
  color: var(--text-primary);
}

.dscb-facts {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  margin-bottom: 10px;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  line-height: 1.7;
  color: var(--text-secondary);
  background: var(--bg-soft);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.dscb-facts p {
  margin: 0;
}

.dscb-facts__block {
  color: var(--color-warning-ink);
}

.dscb-block {
  padding: 8px 10px;
  margin: 0 0 10px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--color-warning-ink);
  background: var(--color-warning-20);
  border-radius: var(--radius-sm);
}

.dscb-footer__block {
  margin-right: auto;
  font-size: var(--text-label);
  color: var(--color-warning-ink);
}

.dscb-footer__submit {
  display: inline-flex;
  margin-left: 8px;
}

.dscb-done p {
  margin: 4px 0 12px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.dscb-done__title {
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--color-success-ink);
}

.dscb-done__skip {
  padding: 6px 10px;
  color: var(--color-warning-ink);
  background: var(--color-warning-20);
  border-radius: var(--radius-sm);
}

.dscb-done__undone {
  font-weight: 600;
  color: var(--color-info-ink);
}
</style>
