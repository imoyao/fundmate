<template>
  <div class="dfd-done">
    <p class="dfd-done__title">已补上关联</p>
    <p>
      已补上 <strong>{{ result.updated }}</strong> 条交易的归属，日志编号
      <strong>#{{ result.log_id }}</strong>
    </p>
    <p v-if="result.recompute">
      份额已按流水重算：<strong>{{ result.quantity_before }}</strong> →
      <strong>{{ result.quantity_after }}</strong> 份
    </p>
    <p v-else-if="result.recompute_skipped" class="dfd-done__mismatch">
      <strong>份额没有重算：</strong>{{ skippedText }}
    </p>
    <p v-else>份额未改动：本次只补了归属，持仓份额保持原值。</p>
    <p
      v-if="result.share_check?.recompute_suggested"
      class="dfd-done__mismatch"
    >
      <strong>份额与流水已不自洽：</strong>{{ result.share_check.hint }}
    </p>
    <el-button
      v-if="!undone"
      type="danger"
      plain
      :loading="undoing"
      @click="emit('undo')"
    >
      撤销本次处理
    </el-button>
    <p v-else class="dfd-done__undone">本次处理已撤销</p>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { DanglingRefReattachResult } from "@/api/reconciliation";

/** 回补成功态（#2866）：显式给出 log_id，并把撤销做成唯一写动作。 */
const props = defineProps<{
  result: DanglingRefReattachResult;
  undone: boolean;
  undoing: boolean;
}>();
const emit = defineEmits<{ undo: [] }>();

/** 后端没重算时的原因（#3384）：说明白为什么份额没变，别让用户以为是没生效。 */
const SKIPPED_TEXT: Record<string, string> = {
  cleared: "目标持仓已清仓，份额该不该归零要看账单，系统不按流水替你决定。",
  no_quantity: "目标持仓当前没有份额，重算不会产生有意义的改动。",
  refused: "按流水算出来的份额会把持仓清零，多半缺买入腿；请先核对交易记录。",
  deleted: "重算会删除该持仓，已中止并请人工核对。"
};
const skippedText = computed(
  () =>
    SKIPPED_TEXT[props.result.recompute_skipped ?? ""] ??
    "该持仓不满足自动重算条件。"
);
</script>

<style scoped>
.dfd-done p {
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.dfd-done__title {
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--color-success-ink);
}

.dfd-done__undone {
  font-weight: 600;
  color: var(--color-info-ink);
}

/* 份额与流水不自洽：这是需要用户决策的事（要不要重算），不是普通说明文字 */
.dfd-done__mismatch {
  color: var(--color-warning-ink);
}
</style>
