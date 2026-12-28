<!--
  RoadArchiveEntry · 历史复盘档案的单条时间线（我的复盘 / 线索）

  AI 摘要与我的备注显式分层，原件不可见时显示约定占位文案；
  本组件只负责展示，不产生任何判断快照。
-->
<template>
  <li class="arch-entry">
    <div class="arch-entry__head">
      <span class="arch-entry__date">{{ entry.date || "—" }}</span>
      <span class="arch-chip">
        {{ entry.kind === "snapshot" ? "我的复盘" : "线索" }}
      </span>
      <span v-if="directionLabelOf(entry)" class="arch-chip arch-chip--dir">
        {{ directionLabelOf(entry) }}
      </span>
    </div>

    <template v-if="entry.kind === 'snapshot'">
      <h5 class="arch-entry__title">{{ entry.data.title }}</h5>
      <p class="arch-entry__body">{{ entry.data.body }}</p>
    </template>

    <template v-else>
      <h5 class="arch-entry__title">{{ entry.data.title }}</h5>
      <p class="arch-entry__source">
        {{ entry.data.site || entry.data.source_type }}
        <a
          v-if="entry.data.url"
          :href="entry.data.url"
          target="_blank"
          rel="noopener noreferrer"
          >原文 ↗</a
        >
      </p>
      <p
        v-if="entry.data.original_status === 'unavailable'"
        class="arch-broken"
      >
        {{ entry.data.original_hint || CURRENT_HINT }}
      </p>
      <details v-if="entry.data.content" class="arch-content">
        <summary>查看正文（{{ entry.data.content.length }} 字）</summary>
        <div class="arch-content__body">{{ entry.data.content }}</div>
      </details>
      <div v-if="entry.data.ai_summary" class="arch-ai">
        <b>AI 摘要</b><span class="arch-flag">自动生成 · 待核对</span>
        <p>{{ entry.data.ai_summary }}</p>
      </div>
      <div v-if="entry.data.note" class="arch-note">
        <b>我的备注：</b>{{ entry.data.note }}
      </div>
    </template>
  </li>
</template>

<script setup lang="ts">
import {
  CURRENT_HINT,
  directionLabelOf,
  type TimelineEntry
} from "../researchArchiveModel";

defineOptions({ name: "RoadArchiveEntry" });

defineProps<{
  entry: TimelineEntry;
}>();
</script>

<style scoped>
.arch-entry {
  padding: var(--space-3);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-left: 3px solid var(--brand-700);
  border-radius: var(--radius-sm);
}

.arch-entry__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-1);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.arch-chip {
  padding: 1px 8px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  background: var(--bg-soft);
  border-radius: var(--radius-pill);
}

.arch-chip--dir {
  color: var(--brand-ink);
  background: var(--brand-100);
}

.arch-entry__title {
  margin: 0 0 var(--space-1);
  font-size: var(--text-small);
  font-weight: 600;
}

.arch-entry__body {
  margin: 0;
  color: var(--text-secondary);
}

.arch-entry__source {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.arch-broken {
  padding: var(--space-2);
  margin: var(--space-2) 0;
  font-size: var(--text-label);
  color: var(--brand-ink);
  background: var(--brand-100);
  border: 1px dashed var(--brand-400);
  border-radius: var(--radius-sm);
}

.arch-content {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-secondary);
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.arch-content summary {
  padding: var(--space-2) var(--space-3);
  color: var(--text-secondary);
  cursor: pointer;
}

.arch-content__body {
  max-height: 240px;
  padding: 0 var(--space-3) var(--space-2);
  overflow: auto;
  line-height: 1.7;
  color: var(--text-secondary);
  white-space: pre-wrap;
  word-break: break-word;
}

.arch-ai {
  padding: var(--space-2) var(--space-3);
  margin: var(--space-2) 0;
  font-size: var(--text-label);
  background: var(--color-info-10);
  border-radius: var(--radius-sm);
}

.arch-flag {
  margin-left: var(--space-2);
  color: var(--text-tertiary-ink);
}

.arch-ai p {
  margin: var(--space-1) 0 0;
}

.arch-note {
  padding: var(--space-2) var(--space-3);
  font-size: var(--text-label);
  color: var(--brand-ink);
  background: var(--brand-100);
  border-radius: var(--radius-sm);
}
</style>
