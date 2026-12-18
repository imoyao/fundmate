<!--
  指标 chips（#1712）：result 信封里的扁平标量 data，一条一枚胶囊。

  为什么单独成组件：`AgentMessageItem.vue` 已贴 400 行规模闸门（`check_vue_size`），
  本 PR 往该文件加「用量小字」后越过阈值，故把这块**纯展示、零状态**的 chips 拆出来
  （与 AgentMessageUsage / AgentThinkingPanel 同一处置，口径与 `<style>` 一并搬走）。

  空对象不渲染：`v-if` 由外层 `message.data` 判，这里不再重复判——外层 data 为
  undefined 时不挂载本组件。
-->
<template>
  <div class="msg__metrics">
    <div v-for="(val, key) in data" :key="key" class="msg__metric">
      <span class="msg__metric-key">{{ key }}</span>
      <span class="msg__metric-val">{{ String(val) }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
defineOptions({ name: "AgentMessageMetrics" });

defineProps<{
  /** 扁平标量记录（调用方已用 isScalarRecord 校过） */
  data: Record<string, unknown>;
}>();
</script>

<style lang="scss" scoped>
.msg__metrics {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: 2px;
}

.msg__metric {
  display: inline-flex;
  gap: 6px;
  align-items: baseline;
  padding: 4px 12px;
  font-size: var(--text-small);
  background-color: var(--bg-subtle);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);
}

.msg__metric-key {
  color: var(--text-tertiary);
}

.msg__metric-val {
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}
</style>
