<!--
  历史决策时间轴（D176）：默认折叠，只在回放历史会话时出现。

  与"数据依据"面板的区别：那个跟随当轮 answer 信封、由 provenance 驱动；
  这个来自 GET /sessions/{id}/traces/，回放时按轮次展示已落库的脱敏 trace。
  刻意不渲染工具返回值——库里本就没有，也不要在这里开新数据出口。
-->
<template>
  <div class="trace">
    <button
      type="button"
      class="trace__toggle"
      :aria-expanded="open ? 'true' : 'false'"
      @click="toggle"
    >
      <el-icon class="trace__icon" :class="{ 'trace__icon--open': open }">
        <ArrowRight />
      </el-icon>
      <span>{{ open ? "收起决策时间轴" : "查看决策时间轴" }}</span>
      <span class="trace__meta">{{ rows.length }} 轮</span>
    </button>
    <div
      v-show="open"
      class="trace__body"
      role="region"
      aria-label="历史决策时间轴"
    >
      <ol class="trace__list">
        <li v-for="row in rows" :key="row.id" class="trace__item">
          <span class="trace__summary">{{ traceRowSummary(row) }}</span>
          <span v-if="traceParamsText(row)" class="trace__params">
            {{ traceParamsText(row) }}
          </span>
          <span
            v-if="row.status !== 'result' || row.blocked"
            class="trace__status"
          >
            {{ row.blocked ? "已拦截" : row.status }}
          </span>
          <span v-if="row.guard_hits.length" class="trace__hits">
            命中：{{ row.guard_hits.join("、") }}
          </span>
        </li>
      </ol>
      <p class="trace__note">仅展示工具名与脱敏参数，不含工具返回值。</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { ArrowRight } from "@element-plus/icons-vue";
import type { AgentTraceRow } from "@/api/agent";
import { traceParamsText, traceRowSummary } from "../agentChatFormat";

defineOptions({ name: "AgentTracePanel" });

defineProps<{ rows: AgentTraceRow[] }>();

const open = ref(false);

function toggle(): void {
  open.value = !open.value;
}
</script>

<style lang="scss" scoped>
.trace {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  width: 100%;
  margin-bottom: var(--space-3);
}

.trace__toggle {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  padding: 4px var(--space-2);
  font-size: var(--text-label);
  color: var(--text-tertiary);
  cursor: pointer;
  background-color: var(--bg-soft);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);

  &:hover {
    color: var(--text-secondary);
    border-color: var(--border-default);
  }

  &:focus-visible {
    outline: var(--focus-ring);
    outline-offset: 2px;
  }
}

.trace__icon {
  transition: transform 0.15s ease;

  &--open {
    transform: rotate(90deg);
  }
}

.trace__meta {
  font-variant-numeric: tabular-nums;
}

.trace__body {
  box-sizing: border-box;
  width: 100%;
  max-height: 320px;
  padding: var(--space-2) var(--space-3);
  margin-top: var(--space-2);
  overflow-y: auto;
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--text-tertiary);
  overflow-wrap: break-word;
  background-color: var(--bg-subtle);
  border-left: 2px solid var(--border-default);
  border-radius: var(--radius-md);
}

.trace__list {
  padding-left: 1.4em;
  margin: 0;
}

.trace__item {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.trace__summary,
.trace__params,
.trace__hits {
  font-variant-numeric: tabular-nums;
}

.trace__summary {
  color: var(--text-secondary);
}

.trace__status {
  color: var(--color-danger);
}

.trace__note {
  margin: var(--space-2) 0 0;
}
</style>
