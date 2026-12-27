<!-- 经理深度报告交付栏（#4154）：导出单文件 HTML / 打印派生 PDF，打印态隐藏。 -->
<template>
  <div class="mrb">
    <button
      type="button"
      class="mrb__btn"
      :disabled="exporting"
      @click="downloadHtml(mgrCode)"
    >
      {{ exporting ? "正在生成…" : "导出单文件 HTML" }}
    </button>
    <button
      type="button"
      class="mrb__btn mrb__btn--ghost"
      :disabled="exporting"
      @click="printPdf(mgrCode)"
    >
      打印 / 存 PDF
    </button>
    <button
      type="button"
      class="mrb__btn mrb__btn--ghost"
      @click="emit('toggle-archive')"
    >
      历史版本 / 归档
    </button>
    <span v-if="exportError" class="mrb__error">{{ exportError }}</span>
  </div>
</template>

<script setup lang="ts">
import { useManagerReportExport } from "../composables/useManagerReportExport";

defineOptions({ name: "ManagerReportExportBar" });
defineProps<{ mgrCode: string }>();
const emit = defineEmits<{ (e: "toggle-archive"): void }>();

const { exporting, exportError, downloadHtml, printPdf } =
  useManagerReportExport();
</script>

<style scoped lang="scss">
.mrb {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.mrb__btn {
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
