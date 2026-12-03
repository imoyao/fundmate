<!-- 连接状态徽章：卡片与详情抽屉共用一份状态语言，避免两处各写一套配色 -->
<template>
  <span class="mcp-status" :class="`mcp-status--${tone}`" :data-state="tone">
    {{ label }}
  </span>
</template>

<script setup lang="ts">
import type { McpConnectionTone } from "../mcpServices";

defineOptions({ name: "McpConnectionBadge" });

defineProps<{
  label: string;
  tone: McpConnectionTone;
}>();
</script>

<style scoped>
.mcp-status {
  flex-shrink: 0;
  padding: 2px 10px;
  font-size: var(--text-label);
  border: 1px solid transparent;
  border-radius: 10px;
}

.mcp-status--connected {
  color: var(--color-success-ink);
  background-color: color-mix(
    in srgb,
    var(--color-success-ink) 10%,
    transparent
  );
  border-color: var(--color-success-ink);
}

/* renewable：令牌已到期但可自动续期 —— 凭据仍是健康的，用绿色弱化，
   不能借警告色（那会把「5 分钟一换」的常态渲染成故障） */
.mcp-status--renewable {
  color: var(--color-success-ink);
  background-color: color-mix(
    in srgb,
    var(--color-success-ink) 6%,
    transparent
  );
  border-color: color-mix(in srgb, var(--color-success-ink) 40%, transparent);
}

.mcp-status--problem {
  color: var(--color-warning-ink);
  background-color: color-mix(
    in srgb,
    var(--color-warning-ink) 10%,
    transparent
  );
  border-color: var(--color-warning-ink);
}

.mcp-status--idle {
  color: var(--text-tertiary-ink);
  background-color: var(--bg-subtle);
  border-color: var(--border-light);
}
</style>
