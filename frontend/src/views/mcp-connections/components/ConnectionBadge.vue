<!-- 连接状态徽章：卡片与详情抽屉共用一份状态语言，避免两处各写一套配色 -->
<template>
  <span class="mcp-status" :class="`mcp-status--${tone}`" :data-state="tone">
    {{ label }}
  </span>
</template>

<script setup lang="ts">
defineOptions({ name: "McpConnectionBadge" });

defineProps<{
  label: string;
  tone: "connected" | "problem" | "idle";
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
