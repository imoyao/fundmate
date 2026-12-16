<script setup lang="ts">
/**
 * 导入状态标签（两套导入页共用，P4 §2.2，docs/design/import-ui-unification.md）。
 *
 * 视觉单一真相源：语义色 / 字号 / focus 环都定义在这里；业务语义（哪一行算
 * 「本地已有」）留给各页面——import/ 页有 11 种状态（statusKind.ts），mcp-import
 * 只有 3 种，强行统一业务映射会把两页状态机搅在一起，只统一**视觉**。
 *
 * `interactive` 渲染为 button（错误行的「点开看原因」交互），并继承 usage 处
 * 透传的 title / aria-label；非交互渲染 span。variant 即视觉语义：
 * new=可导入（绿）/ dup=本地已有（灰）/ error=无法导入（红 + 点状下划线）。
 */
defineOptions({ name: "ImportStatusTag" });

withDefaults(
  defineProps<{
    variant: "new" | "dup" | "error";
    /** true 渲染为 button；false 渲染为 span */
    interactive?: boolean;
  }>(),
  { interactive: false }
);

const emit = defineEmits<{ activate: [] }>();
</script>

<template>
  <button
    v-if="interactive"
    type="button"
    class="import-status"
    :class="`is-${variant}`"
    @click="emit('activate')"
  >
    <slot />
  </button>
  <span v-else class="import-status" :class="`is-${variant}`"><slot /></span>
</template>

<style scoped>
/* 视觉从 mcp-import/FlowPreviewTable.vue 原样迁出（改前截图目视等价） */
.import-status {
  font-size: var(--text-label);
}

.import-status.is-new {
  color: var(--color-success);
}

.import-status.is-dup {
  color: var(--text-secondary);
}

.import-status.is-error {
  padding: 0;
  font: inherit;
  color: var(--color-danger-ink);
  text-decoration: underline dotted;
  text-underline-offset: 2px;
  cursor: pointer;
  background: none;
  border: 0;

  &:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
}
</style>
