<!--
  同步导入 · 第 2 步：预览与勾选（#3328 / UI 重设计 #3332 / 布局再优化 #3334）。

  布局口径对齐文件导入页：概览条 → 表格 → 底部操作条。
  老版左右分栏把「已选几笔」和「导入按钮」塞在左列，眼睛要在左右之间来回跳；
  改成从上到下一条线后，先看结论、再核对行、最后在底部落动作。

  默认只勾「新增」：重复行（本地已有同一笔）默认不勾，因为**多记一笔是真实损失**
  ——持仓、成本、收益全被带偏；漏勾只需再点一次。错误行连复选框都不给。
  这套口径在 `mcpFlowSelection` 里，有 14 个用例兜着。
-->
<template>
  <div class="preview-stack">
    <ImportFlowCard class="preview-overview">
      <div class="preview-overview__row">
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

        <div class="preview-target">
          <span>写入</span>
          <strong>{{ ledgerName }}</strong>
        </div>

        <div class="preview-selected">
          <span>本次已选</span>
          <strong>{{ checkedCount }} 笔</strong>
        </div>
      </div>
    </ImportFlowCard>

    <ImportFlowCard class="preview-main">
      <div class="preview-main__head">
        <div>
          <h2 class="preview-main__title">待导入流水</h2>
          <p class="preview-main__hint">
            默认只勾新增行；「本地已有」需你自己确认，取消勾选不会丢数据。
            <template v-if="counts.error"
              >点表格里的「无法导入」可查看具体原因。</template
            >
          </p>
        </div>
        <div class="preview-main__tools">
          <el-radio-group
            :model-value="viewFilter"
            size="small"
            @update:model-value="onFilterChange"
          >
            <el-radio-button value="all">全部</el-radio-button>
            <el-radio-button value="selected"
              >只看导入数据（{{ checkedCount }}）</el-radio-button
            >
            <el-radio-button v-if="counts.error" value="error"
              >只看无法导入（{{ counts.error }}）</el-radio-button
            >
          </el-radio-group>
          <span class="preview-main__page"
            >第 {{ page }} / {{ pageCount }} 页</span
          >
        </div>
      </div>

      <FlowPreviewTable
        :rows="pageRows"
        :checked="checked"
        :refreshing-key="refreshingKey"
        :refreshed-key="refreshedKey"
        @toggle="onToggle"
        @toggle-page="onTogglePage"
        @refresh-detail="onRefreshDetail"
      />

      <el-pagination
        v-if="pageCount > 1"
        :current-page="page"
        :page-size="PAGE_SIZE"
        :total="visibleTotal"
        layout="prev, pager, next"
        small
        class="preview-pager"
        @current-change="onPageChange"
      />
    </ImportFlowCard>

    <div class="preview-actions">
      <p class="preview-actions__hint">
        多记一笔会带偏持仓与成本；漏勾只需再导一次。
      </p>
      <div class="preview-actions__buttons">
        <el-button size="large" @click="emit('back')">重新选范围</el-button>
        <el-button
          type="primary"
          size="large"
          :disabled="!checkedCount"
          :loading="committing"
          @click="emit('commit')"
        >
          导入 {{ checkedCount }} 笔
        </el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { McpFlowPreview } from "@/api/mcp";
import ImportFlowCard from "@/views/asset/investment/import/components/ImportFlowCard.vue";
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
  visibleTotal: number;
  checkedCount: number;
  committing: boolean;
  /** 表格筛选：全部 / 只看已选 / 只看无法导入 */
  viewFilter: "all" | "selected" | "error";
  /** 正在手动重拉详情的行 key（透传给表格按钮显示 loading） */
  refreshingKey: string;
  /** 最近一次重拉成功的行 key（表格据此关闭详情抽屉） */
  refreshedKey: string;
}>();

const emit = defineEmits<{
  toggle: [row: KeyedFlowRow];
  "toggle-page": [value: boolean];
  "update:page": [value: number];
  "update:view-filter": [value: "all" | "selected" | "error"];
  back: [];
  commit: [];
  "refresh-detail": [row: KeyedFlowRow];
}>();

// 用具名函数而不是模板内联箭头：内联写法的 row 参数在 vue-tsc 里拿不到
// emit 的签名推断，会退化成隐式 any（模板不报错，等 vitest 挂载时才炸）
function onToggle(row: KeyedFlowRow): void {
  emit("toggle", row);
}

function onTogglePage(value: boolean): void {
  emit("toggle-page", value);
}

function onRefreshDetail(row: KeyedFlowRow): void {
  emit("refresh-detail", row);
}

function onPageChange(value: number): void {
  emit("update:page", value);
}

/** el-radio-group 回调是宽泛的 string|number|boolean，收窄到本组件的三态。 */
function onFilterChange(value: string | number | boolean): void {
  if (value === "all" || value === "selected" || value === "error") {
    emit("update:view-filter", value);
  }
}
</script>

<style scoped lang="scss">
.preview-stack {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.preview-overview__row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-5);
  align-items: center;
  justify-content: space-between;
}

.preview-primary {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);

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
  flex-wrap: wrap;
  gap: var(--space-5);
  padding: 0;
  margin: 0;

  div {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    font-size: var(--text-label);
  }

  dt {
    color: var(--text-secondary);
  }

  dd {
    margin: 0;
    font-size: var(--text-body);
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);
  }

  .is-error {
    color: var(--color-danger);
  }
}

.preview-target {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-2) var(--space-3);
  font-size: var(--text-label);
  color: var(--text-secondary);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);

  strong {
    font-size: var(--text-body);
    font-weight: 600;
    color: var(--text-primary);
  }
}

.preview-selected {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  align-items: flex-end;
  font-size: var(--text-label);
  color: var(--text-secondary);

  strong {
    font-size: var(--text-title);
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);
  }
}

.preview-main {
  min-width: 0;
}

.preview-main__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: var(--space-3);
}

.preview-main__title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.preview-main__hint {
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.preview-main__tools {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;
}

.preview-main__page {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.preview-pager {
  justify-content: flex-end;
  margin-top: var(--space-3);
}

.preview-actions {
  position: sticky;
  bottom: 0;
  z-index: 2;
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3) var(--space-4);
  background-color: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
}

.preview-actions__hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.preview-actions__buttons {
  display: flex;
  gap: var(--space-2);
  align-items: center;

  // Element Plus 的相邻按钮左边距是横向设计的，这里用 flex gap 统一控制
  :deep(.el-button + .el-button) {
    margin-left: 0;
  }
}
</style>
