<!-- 经理深度报告交付栏（#4154）：历史版本入口 + 导出下拉（单文件 HTML / 保存为 PDF），打印态隐藏。 -->
<template>
  <div class="mrb">
    <button
      type="button"
      class="mrb__btn mrb__btn--ghost"
      @click="emit('toggle-archive')"
    >
      历史版本
    </button>
    <el-dropdown trigger="click" :disabled="exporting" @command="onCommand">
      <button type="button" class="mrb__btn" :disabled="exporting">
        {{ exporting ? "正在生成…" : "导出" }}
        <span class="mrb__caret" aria-hidden="true">▾</span>
      </button>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item command="html">HTML 单文件</el-dropdown-item>
          <el-dropdown-item command="pdf">保存为 PDF</el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
    <span v-if="exportError" class="mrb__error">{{ exportError }}</span>
  </div>
</template>

<script setup lang="ts">
import { useManagerReportExport } from "../composables/useManagerReportExport";

defineOptions({ name: "ManagerReportExportBar" });
const props = defineProps<{ mgrCode: string; mgrName?: string }>();
const emit = defineEmits<{ (e: "toggle-archive"): void }>();

const { exporting, exportError, downloadHtml, printPdf } =
  useManagerReportExport();

function onCommand(command: string) {
  if (exporting.value) return;
  // 下载文件名用经理姓名 + 日期派生（见 managerReportFileName），不把内部编码写进文件名
  if (command === "html") {
    void downloadHtml(props.mgrCode, undefined, props.mgrName);
  } else if (command === "pdf") void printPdf(props.mgrCode);
}
</script>

<style scoped lang="scss">
.mrb {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.mrb__btn {
  display: inline-flex;
  gap: 4px;
  align-items: center;
  padding: var(--space-2) var(--space-3);
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-inverse);
  cursor: pointer;
  background: var(--brand-700);
  border: 1px solid var(--brand-700);
  border-radius: var(--radius-button);
}

.mrb__btn--ghost {
  color: var(--brand-700);
  background: transparent;
}

.mrb__btn:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}

.mrb__caret {
  font-size: var(--text-label);
  line-height: 1;
}

.mrb__error {
  font-size: var(--text-label);
  color: var(--color-rise-ink);
}

@media print {
  .mrb {
    display: none;
  }
}
</style>
