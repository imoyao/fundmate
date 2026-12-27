<!--
  AppDrawer · 通用右侧抽屉骨架（对账工作台/流水抽屉共用）

  - 宽度唯一来源 `--drawer-width`（窄屏自动铺满），组件内不再写 720px 字面量；
  - header 固定、body 单一滚动、footer 固定在底部（操作区不随长内容滚走）；
  - 内嵌二级弹窗时由调用方传入 `nestedOpen`：关掉抽屉遮罩并把内容淡出，
    只留弹窗一层（状态由 `useNestedDialog` 提供，close 语义留在调用方）。
-->
<template>
  <el-drawer
    :model-value="modelValue"
    :size="size"
    direction="rtl"
    append-to-body
    :modal="!nestedOpen"
    :class="['app-drawer', { 'is-dimmed': nestedOpen }]"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template v-if="$slots.header" #header>
      <slot name="header" />
    </template>
    <slot />
    <template v-if="$slots.footer" #footer>
      <slot name="footer" />
    </template>
  </el-drawer>
</template>

<script setup lang="ts">
defineOptions({ name: "AppDrawer" });

withDefaults(
  defineProps<{
    modelValue: boolean;
    /** 默认走全局 `--drawer-width`；只有明确需要更窄的特殊抽屉才传值 */
    size?: string;
    /** 抽屉内二级弹窗是否打开（打开时关遮罩 + 内容淡出） */
    nestedOpen?: boolean;
  }>(),
  { size: "var(--drawer-width)", nestedOpen: false }
);

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
}>();
</script>

<style lang="scss">
.app-drawer {
  .el-drawer__header {
    padding: var(--space-compact) var(--space-standard) var(--space-3);
    margin-bottom: 0;
    border-bottom: 1px solid var(--border-light);
  }

  .el-drawer__body {
    padding: var(--space-compact) var(--space-standard);
  }

  .el-drawer__footer {
    padding: var(--space-3) var(--space-standard);
    border-top: 1px solid var(--border-light);
  }

  &.is-dimmed {
    .el-drawer__header,
    .el-drawer__body,
    .el-drawer__footer {
      pointer-events: none;
      opacity: 0.3;
      transition: opacity 0.18s ease;
    }
  }
}
</style>
