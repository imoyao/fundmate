<!-- 归档段顶部的清空入口：只清已读 / 过期提醒，待办与未读提醒不动。 -->
<template>
  <div class="notice-archive">
    <span class="notice-archive__hint">
      已读 / 过期提醒保留 90 天自动清理；待办与未读提醒不动。
    </span>
    <el-button
      class="notice-archive__action"
      :loading="loading"
      @click="emit('clear')"
    >
      清空归档 {{ count }}
    </el-button>
  </div>
</template>

<script setup lang="ts">
defineProps<{
  count: number;
  loading?: boolean;
}>();

const emit = defineEmits<{
  (e: "clear"): void;
}>();
</script>

<style lang="scss" scoped>
.notice-archive {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--space-3);
}

.notice-archive__hint {
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

.notice-archive__action {
  --el-button-border-color: var(--border-default);
  --el-button-hover-border-color: var(--brand-700);
}
</style>
