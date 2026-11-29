<!--
  同步导入 · 第 2 步：预览与勾选（#3328）。

  默认只勾「新增」：重复行（本地已有同一笔）默认不勾，因为**多记一笔是真实损失**
  ——持仓、成本、收益全被带偏；漏勾只需再点一次。错误行连复选框都不给。
  这套口径在 `mcpFlowSelection` 里，有 14 个用例兜着。
-->
<template>
  <section class="flow-preview">
    <div class="flow-preview__stats">
      <span>上游 {{ counts.total }} 笔</span>
      <span class="is-new">新增 {{ counts.new }}</span>
      <span class="is-dup">本地已有 {{ counts.duplicate }}</span>
      <span v-if="counts.error" class="is-err"
        >无法导入 {{ counts.error }}</span
      >
      <span class="flow-preview__target">→ {{ ledgerName }}</span>
    </div>

    <FlowPreviewTable
      :rows="pageRows"
      :checked="checked"
      @toggle="onToggle"
      @toggle-page="onTogglePage"
    />

    <el-pagination
      v-if="pageCount > 1"
      :current-page="page"
      :page-size="PAGE_SIZE"
      :total="total"
      layout="prev, pager, next"
      small
      class="flow-preview__pager"
      @current-change="onPageChange"
    />

    <div class="flow-preview__actions">
      <el-button @click="emit('back')">重新选范围</el-button>
      <el-button
        type="primary"
        :disabled="!checkedCount"
        :loading="committing"
        @click="emit('commit')"
      >
        导入 {{ checkedCount }} 笔
      </el-button>
    </div>
  </section>
</template>

<script setup lang="ts">
import type { McpFlowPreview } from "@/api/mcp";
import type { KeyedFlowRow } from "../mcpFlowTypes";
import { PAGE_SIZE } from "../composables/useFlowImport";
import FlowPreviewTable from "./FlowPreviewTable.vue";

defineOptions({ name: "McpFlowPreviewStep" });

defineProps<{
  counts: McpFlowPreview["counts"];
  ledgerName: string;
  pageRows: KeyedFlowRow[];
  checked: Set<string>;
  page: number;
  pageCount: number;
  total: number;
  checkedCount: number;
  committing: boolean;
}>();

const emit = defineEmits<{
  toggle: [row: KeyedFlowRow];
  "toggle-page": [value: boolean];
  "update:page": [value: number];
  back: [];
  commit: [];
}>();

// 用具名函数而不是模板内联箭头：内联写法的 row 参数在 vue-tsc 里拿不到
// emit 的签名推断，会退化成隐式 any（模板不报错，等 vitest 挂载时才炸）
function onToggle(row: KeyedFlowRow): void {
  emit("toggle", row);
}

function onTogglePage(value: boolean): void {
  emit("toggle-page", value);
}

function onPageChange(value: number): void {
  emit("update:page", value);
}
</script>

<style scoped>
.flow-preview__stats {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-bottom: var(--space-2);
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.flow-preview__stats .is-new {
  color: var(--color-success);
}

.flow-preview__stats .is-dup {
  color: var(--text-secondary);
}

.flow-preview__stats .is-err {
  color: var(--color-danger);
}

.flow-preview__target {
  margin-left: auto;
}

.flow-preview__pager {
  justify-content: flex-end;
  margin-top: var(--space-2);
}

.flow-preview__actions {
  display: flex;
  gap: var(--space-2);
  justify-content: flex-end;
  margin-top: var(--space-3);
}
</style>
