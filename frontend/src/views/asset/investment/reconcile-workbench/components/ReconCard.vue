<template>
  <!-- 对账中心小卡片统一外壳：一套圆角/边框/留白/阴影语言，不再各卡自写 -->
  <component :is="tag" class="recon-card">
    <slot />
  </component>
</template>

<script setup lang="ts">
defineOptions({ name: "ReconCard" });

withDefaults(defineProps<{ tag?: string }>(), { tag: "article" });
</script>

<style scoped>
.recon-card {
  display: block;
  min-width: 0;
  padding: var(--space-3) var(--space-compact);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-raised);
  transition: border-color 0.15s ease;
}

.recon-card:hover {
  border-color: var(--border-default);
}
</style>
