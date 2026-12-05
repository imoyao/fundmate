<!--
  导入流程共用卡片壳。

  与 ImportSteps.vue 同一层：文件导入与 MCP 流水导入共用，避免「同一套两列卡片」
  在三个步骤里各写一份样式。只管外壳与标题，内容与样式归调用方。
-->
<template>
  <section class="import-flow-card">
    <h2 v-if="title" class="import-flow-card__title">{{ title }}</h2>
    <slot />
  </section>
</template>

<script setup lang="ts">
defineOptions({ name: "ImportFlowCard" });

withDefaults(defineProps<{ title?: string }>(), { title: "" });
</script>

<style scoped>
.import-flow-card {
  padding: var(--space-4);
  background-color: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
}

.import-flow-card__title {
  margin: 0 0 var(--space-3);
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}
</style>
