<!--
  报告页双模式导航条（#4167，对齐 IMA design.md §3.2）：
  分页模式：左上角模式切换 + 翻页箭头，中间页签，右侧页码；
  连续滚动模式：只保留模式切换（页签 / 箭头 / 页码收起），
  页内导航交给页头右上角的 PageTocMenu（形态 B），避免顶部出现两套跳转入口。
-->
<template>
  <nav
    class="rnb"
    :class="{ 'rnb--solo': mode !== 'paged' }"
    aria-label="报告浏览模式与章节"
  >
    <span class="rnb__modebox">
      <span class="rnb__seg" role="group" aria-label="浏览模式">
        <button
          v-for="item in MODES"
          :key="item.key"
          type="button"
          :class="{ 'is-on': mode === item.key }"
          :aria-pressed="mode === item.key"
          @click="emit('update:mode', item.key)"
        >
          {{ item.label }}
        </button>
      </span>
      <template v-if="mode === 'paged'">
        <button
          type="button"
          class="rnb__arrow"
          aria-label="上一页"
          :disabled="index <= 0"
          @click="emit('step', -1)"
        >
          ‹
        </button>
        <button
          type="button"
          class="rnb__arrow"
          aria-label="下一页"
          :disabled="index >= tabs.length - 1"
          @click="emit('step', 1)"
        >
          ›
        </button>
      </template>
    </span>
    <template v-if="mode === 'paged'">
      <button
        v-for="tab in tabs"
        :key="tab.id"
        type="button"
        :class="{ 'is-on': activeTab === tab.id }"
        :aria-current="activeTab === tab.id ? 'page' : undefined"
        @click="emit('navigate', tab.id)"
      >
        {{ tab.name }}
      </button>
      <span class="rnb__sp" />
      <span class="rnb__info">{{ pageInfo }}</span>
    </template>
  </nav>
</template>

<script setup lang="ts">
import type {
  ReportTab,
  ReportViewMode
} from "../composables/useManagerReportView";

defineOptions({ name: "ReportNavBar" });

const MODES: Array<{ key: ReportViewMode; label: string }> = [
  { key: "paged", label: "分页浏览" },
  { key: "scroll", label: "连续滚动" }
];

defineProps<{
  mode: ReportViewMode;
  tabs: ReportTab[];
  activeTab: string;
  index: number;
  pageInfo: string;
}>();

const emit = defineEmits<{
  (e: "update:mode", mode: ReportViewMode): void;
  (e: "navigate", id: string): void;
  (e: "step", delta: number): void;
}>();
</script>

<style lang="scss" scoped>
.rnb {
  position: sticky;
  top: 0;
  z-index: 3;
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  padding: var(--space-2) 0;
  background: var(--bg-page);
  border-bottom: 1px solid var(--border-light);
}

.rnb__modebox {
  display: flex;
  gap: var(--space-1);
  align-items: center;
  padding-right: var(--space-3);
  margin-right: var(--space-1);
  border-right: 1px solid var(--border-light); /* col-divider-allow #4167 工具条模式切换与页签组之间的短竖线，非栏间分割线 */
}

/* 连续滚动模式没有页签组，分隔线与右侧留白一并收起，不留空占位 */
.rnb--solo .rnb__modebox {
  padding-right: 0;
  margin-right: 0;
  border-right: none;
}

.rnb__seg {
  display: inline-flex;
  gap: 2px;
}

.rnb button {
  padding: 4px 10px;
  font-family: var(--font-sans);
  font-size: var(--text-label);
  line-height: 1.4;
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-button);
}

.rnb button.is-on {
  color: var(--text-inverse);
  background: var(--brand-600);
  border-color: var(--brand-600);
}

.rnb button:focus-visible {
  outline: 2px solid var(--brand-600);
  outline-offset: 2px;
}

.rnb button:disabled {
  visibility: hidden;
}

.rnb__arrow {
  font-family: var(--font-mono);
}

.rnb__sp {
  flex: 1;
}

.rnb__info {
  font-family: var(--font-mono);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

@media print {
  .rnb {
    display: none;
  }
}
</style>
