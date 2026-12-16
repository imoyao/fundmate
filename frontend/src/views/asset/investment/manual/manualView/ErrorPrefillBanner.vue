<script setup lang="ts">
/**
 * 错误行补录提示条（设计 docs/design/error-row-prefill.md §5）。
 *
 * 视觉语言与 ImportStatusTag / import-ui-unification 同一套：
 * - 字阶 --text-label / --text-small、focus ring --focus-ring；
 * - info 浅底、深墨文字；「请核对」短语用 warning-ink 强调（不整条染黄）；
 * - 清除按钮 default 档（32px），与工具条同档。
 *
 * 不替用户选操作类型、不自动提交——这条只解释「数据从哪来、要做什么」。
 */
import type { ErrorRowPrefill } from "@/views/asset/investment/mcp-import/components/errorPrefill";
import { filledFieldCount } from "@/views/asset/investment/mcp-import/components/errorPrefill";

defineProps<{ data: ErrorRowPrefill }>();
const emit = defineEmits<{ clear: [] }>();
</script>

<template>
  <div class="error-prefill-banner" role="status">
    <div class="epb-body">
      <p class="epb-title">
        从连接器补录<span v-if="data.opName">：{{ data.opName }}</span>
      </p>
      <p v-if="data.error" class="epb-reason">{{ data.error }}</p>
      <p class="epb-hint">
        已填 {{ filledFieldCount(data) }} 项上游数据，
        <strong>请逐项核对后再记账</strong>；操作类型请自行选择
      </p>
    </div>
    <el-button plain @click="emit('clear')">清除预填</el-button>
  </div>
</template>

<style scoped>
.error-prefill-banner {
  display: flex;
  gap: var(--space-4);
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3);
  background: var(--bg-page);
  border: 1px solid var(--border-default);
  border-radius: 8px;
}

.epb-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 0;
}

.epb-title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.epb-reason {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
  overflow-wrap: anywhere;
}

.epb-hint {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.epb-hint strong {
  font-weight: 600;
  color: var(--color-warning-ink);
}

/* 按钮 focus 环与全站一致（import-ui-unification §2.2） */
.error-prefill-banner :deep(.el-button):focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
</style>
