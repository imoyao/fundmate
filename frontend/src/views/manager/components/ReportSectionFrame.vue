<!--
  每页五件套外壳（#4167，design.md §2.1）：页头（编号/结论式标题/一句说明）→
  内容插槽 → 小结框（正文之后的判断收口）→ 翻页按钮。分页模式下隐藏翻页按钮交给 nav 条。
-->
<template>
  <div class="rsf">
    <div class="rsf__head">
      <span class="rsf__idx">{{ idx }}</span>
      <span class="rsf__part">{{ part }}</span>
      <h2 class="rsf__title">{{ title }}</h2>
    </div>
    <p v-if="lead" class="rsf__lead">{{ lead }}</p>
    <div class="rsf__body"><slot /></div>
    <div v-if="summary" class="rsf__mini">
      <b>小结：</b><ReportHighlightText :text="summary" />
    </div>
    <div v-if="mode === 'scroll'" class="rsf__pager">
      <button
        type="button"
        :disabled="!prev"
        @click="prev && emit('navigate', prev)"
      >
        ‹ 上一页
      </button>
      <button
        type="button"
        :disabled="!next"
        @click="next && emit('navigate', next)"
      >
        下一页 ›
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { ReportViewMode } from "../composables/useManagerReportView";
import ReportHighlightText from "./ReportHighlightText.vue";

defineOptions({ name: "ReportSectionFrame" });

defineProps<{
  idx: string;
  part: string;
  title: string;
  lead?: string;
  summary?: string;
  mode: ReportViewMode;
  prev?: string;
  next?: string;
}>();

const emit = defineEmits<{ (e: "navigate", id: string): void }>();
</script>

<style lang="scss" scoped>
.rsf__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  align-items: baseline;
  margin-bottom: var(--space-2);
}

.rsf__idx {
  font-family: var(--font-mono);
  font-size: var(--text-small);
  color: var(--brand-700);
}

.rsf__part {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  letter-spacing: 0.1em;
}

.rsf__title {
  width: 100%;
  max-width: 46em;
  margin: 0;
  font-size: var(--text-title);
  font-weight: 700;
  line-height: 1.4;
  color: var(--text-primary);
  text-wrap: balance;
}

.rsf__lead {
  margin: 0 0 var(--space-3);
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.rsf__mini {
  padding: var(--space-3) var(--space-4);
  margin: var(--space-4) 0 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
  background: var(--bg-muted);
  border-radius: var(--radius-xs);
}

.rsf__mini b {
  color: var(--text-primary);
}

.rsf__body {
  display: grid;
  gap: var(--space-3);
}

.rsf__pager {
  display: flex;
  justify-content: space-between;
  margin-top: var(--space-5);
}

.rsf__pager button {
  padding: 7px 14px;
  font-family: var(--font-sans);
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-button);
}

.rsf__pager button:hover {
  color: var(--brand-700);
  border-color: var(--brand-700);
}

.rsf__pager button:disabled {
  visibility: hidden;
}

@media print {
  .rsf__pager {
    display: none;
  }
}
</style>
