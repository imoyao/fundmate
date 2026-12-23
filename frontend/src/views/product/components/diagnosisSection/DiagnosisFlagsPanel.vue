<!--
  基金体检 ①「红旗信号」段（#1941 四段 IA 修订）。

  一段回答一个问题：**有没有需要核查的事实异常**。
  行高 56–64px，级别用「文字级色 + 中文标签」，不靠颜色单独编码；
  不可算的检查收成淡色附注，零触发一行收口。
-->
<template>
  <div class="flags-panel">
    <p v-if="!block.available" class="flags-panel__hint">
      {{ block.reason ?? "红旗信号暂不可用" }}
    </p>
    <p v-else-if="!block.items.length" class="flags-panel__empty">
      未触发本地可算红旗信号
    </p>
    <ul v-else class="flags-panel__list">
      <li v-for="flag in block.items" :key="flag.id" class="flags-panel__row">
        <span class="flags-panel__level" :class="`is-${flag.level}`">
          {{ levelLabel(flag.level) }}
        </span>
        <span class="flags-panel__body">
          <span class="flags-panel__title">{{ flag.title }}</span>
          <span class="flags-panel__detail">{{ flag.detail }}</span>
        </span>
      </li>
    </ul>
    <p
      v-for="check in block.unavailable_checks"
      :key="check.id"
      class="flags-panel__hint"
    >
      {{ check.reason }}
    </p>
  </div>
</template>

<script setup lang="ts">
import type { FundDiagnosisRedFlags } from "@/api/products";
import { levelLabel } from "../diagnosisModel";

defineOptions({ name: "DiagnosisFlagsPanel" });

defineProps<{ block: FundDiagnosisRedFlags }>();
</script>

<style scoped>
.flags-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.flags-panel__hint,
.flags-panel__empty {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.flags-panel__list {
  display: flex;
  flex-direction: column;
  padding: 0;
  margin: 0;
  list-style: none;
}

.flags-panel__row {
  display: flex;
  gap: var(--space-2);
  align-items: flex-start;
  padding: var(--space-2) 0;
  border-top: 1px solid var(--border-subtle);
}

.flags-panel__row:first-child {
  border-top: none;
}

/* 级别徽章：文字级色 + 中文标签**同时出现**（不靠颜色单独编码，色盲可读）。
   底色沿用 --bg-subtle，避免「三档三条线」同色难分。 */
.flags-panel__level {
  flex-shrink: 0;
  min-width: 28px;
  padding: 1px var(--space-1);
  font-size: var(--text-label);
  font-weight: 600;
  line-height: 18px;
  text-align: center;
  background: var(--bg-subtle);
  border-radius: var(--radius-sm);
}

.flags-panel__level.is-high {
  color: var(--color-danger-ink);
}

.flags-panel__level.is-mid {
  color: var(--color-warning-ink);
}

.flags-panel__level.is-low {
  color: var(--text-secondary);
}

.flags-panel__body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.flags-panel__title {
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.flags-panel__detail {
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
  overflow-wrap: anywhere;
}
</style>
