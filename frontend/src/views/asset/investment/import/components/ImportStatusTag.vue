<script setup lang="ts">
/**
 * 导入状态标签（两套导入页共用，P4 §2.2，docs/design/import-ui-unification.md）。
 *
 * 视觉单一真相源：语义色 / 字号 / focus 环都定义在这里；业务语义（哪一行算
 * 「本地已有」）留给各页面——import/ 页有 11 种状态（statusKind.ts），mcp-import
 * 只有 3 种，强行统一业务映射会把两页状态机搅在一起，只统一**视觉**。
 *
 * variant 是四语义色（success / warning / info / danger），与 EP type 及本仓
 * colors.css 语义 token 对齐；两页用同一套词汇描述严重度（二期起）。
 *
 * appearance 决定形态：
 * - `text`（默认）：纯文字标签（mcp-import 预览表三态的既有视觉）。
 *   success=绿字 / info=灰字 / warning=深金文字 / danger=红字+点状下划线。
 * - `pill`：胶囊标签（import/ 页状态列的既有视觉），内部渲染 el-tag，
 *   type 直通 variant、尺寸固定 small（表格行内密度语义，非按钮档位债）。
 *
 * `interactive` 仅 text 模式有意义（错误行「点开看原因」交互），渲染为 button
 * 并继承 usage 处透传的 title / aria-label；非交互渲染 span。pill 模式忽略。
 */
import type { StatusVariant } from "../composables/statusVariant";

defineOptions({ name: "ImportStatusTag" });

withDefaults(
  defineProps<{
    variant: StatusVariant;
    /** text=纯文字（默认）/ pill=胶囊（el-tag 壳） */
    appearance?: "text" | "pill";
    /** true 渲染为 button；false 渲染为 span（仅 text 形态） */
    interactive?: boolean;
  }>(),
  { appearance: "text", interactive: false }
);

const emit = defineEmits<{ activate: [] }>();
</script>

<template>
  <button
    v-if="appearance === 'text' && interactive"
    type="button"
    class="import-status"
    :class="`is-${variant}`"
    @click="emit('activate')"
  >
    <slot />
  </button>
  <span
    v-else-if="appearance === 'text'"
    class="import-status"
    :class="`is-${variant}`"
    ><slot
  /></span>
  <el-tag v-else :type="variant" size="small" disable-transitions
    ><slot
  /></el-tag>
</template>

<style scoped>
/* 视觉从 mcp-import/FlowPreviewTable.vue 原样迁出（改前截图目视等价） */
.import-status {
  font-size: var(--text-label);
}

.import-status.is-success {
  color: var(--color-success);
}

.import-status.is-info {
  color: var(--text-secondary);
}

/* text 形态的 warning 目前没有消费方（mcp-import 三态 + import 页状态列用
   pill），但词汇先收进组件——第三页要用时直接 variant="warning"，
   不再各页手写。文字级警告色见 colors.css #1545。 */
.import-status.is-warning {
  color: var(--color-warning-ink);
}

.import-status.is-danger {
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
