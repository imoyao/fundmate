<!--
  同步导入 · 第 2 步：预览与勾选（#3328 / UI 重设计 #3332）。

  两列布局：左列是「决策区」——四笔账一眼看清（上游 / 新增 / 已有 / 已选），
  导入按钮就贴在「已选」下面；右列是表格，宽度让给标的与金额。
  老版把统计、表格、按钮纵向堆满整屏，扫一眼要上下跑三趟。

  默认只勾「新增」：重复行（本地已有同一笔）默认不勾，因为**多记一笔是真实损失**
  ——持仓、成本、收益全被带偏；漏勾只需再点一次。错误行连复选框都不给。
  这套口径在 `mcpFlowSelection` 里，有 14 个用例兜着。
-->
<template>
  <div class="preview-cols">
    <section class="flow-card preview-side">
      <h2 class="flow-card__title">导入概览</h2>

      <div class="preview-primary">
        <strong>{{ counts.new }}</strong>
        <span>笔新增可导入</span>
      </div>

      <dl class="preview-stats">
        <div>
          <dt>上游共</dt>
          <dd>{{ counts.total }} 笔</dd>
        </div>
        <div>
          <dt>本地已有</dt>
          <dd>{{ counts.duplicate }} 笔</dd>
        </div>
        <div v-if="counts.error">
          <dt>无法导入</dt>
          <dd class="is-error">{{ counts.error }} 笔</dd>
        </div>
      </dl>

      <div class="preview-target">写入 {{ ledgerName }}</div>

      <div class="preview-selected">
        <span>本次已选</span>
        <strong>{{ checkedCount }} 笔</strong>
      </div>

      <el-button
        type="primary"
        size="large"
        class="preview-submit"
        :disabled="!checkedCount"
        :loading="committing"
        @click="emit('commit')"
      >
        导入 {{ checkedCount }} 笔
      </el-button>
      <el-button class="preview-back" @click="emit('back')"
        >重新选范围</el-button
      >

      <p class="preview-tip">
        「本地已有」默认不勾——多记一笔会带偏持仓与成本。
      </p>
    </section>

    <section class="flow-card preview-main">
      <div class="preview-main__head">
        <h2 class="flow-card__title">待导入流水</h2>
        <span class="preview-main__page"
          >第 {{ page }} / {{ pageCount }} 页</span
        >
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
        class="preview-pager"
        @current-change="onPageChange"
      />
    </section>
  </div>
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

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.preview-cols {
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  gap: var(--space-3);
  align-items: start;

  @include bp.below("lg") {
    grid-template-columns: minmax(0, 1fr);
  }
}

.flow-card {
  padding: var(--space-4);
  background-color: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
}

.flow-card__title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.preview-primary {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-4) 0 var(--space-3);
  border-bottom: 1px solid var(--divider-default);

  strong {
    font-size: var(--text-num-hero);
    font-variant-numeric: tabular-nums;
    line-height: 1.2;
    color: var(--color-success-ink);
  }

  span {
    font-size: var(--text-label);
    color: var(--text-secondary);
  }
}

.preview-stats {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3) 0;
  margin: 0;

  div {
    display: flex;
    justify-content: space-between;
    font-size: var(--text-label);
  }

  dt {
    color: var(--text-secondary);
  }

  dd {
    margin: 0;
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);
  }

  .is-error {
    color: var(--color-danger);
  }
}

.preview-target {
  padding: var(--space-2) var(--space-3);
  font-size: var(--text-label);
  color: var(--text-secondary);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.preview-selected {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding: var(--space-4) 0 var(--space-3);
  font-size: var(--text-label);
  color: var(--text-secondary);

  strong {
    font-size: var(--text-title);
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);
  }
}

.preview-submit,
.preview-back {
  width: 100%;
}

.preview-tip {
  margin: var(--space-4) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.preview-main {
  min-width: 0;
}

.preview-main__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin-bottom: var(--space-3);
}

.preview-main__page {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.preview-pager {
  justify-content: flex-end;
  margin-top: var(--space-3);
}
</style>
