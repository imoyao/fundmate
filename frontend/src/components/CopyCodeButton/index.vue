<!--
  CopyCodeButton · 复制编码按钮（#1864）

  编码复制的**唯一实现**：产品列（ProductDisplay）、产品详情页识别卡、以及任何
  展示资产编码的地方都复用这一个组件。纯图标（Lucide `copy` / `check`），
  复制成功短暂切成勾形，2s 后复原；失败/无编码时给出明确反馈而不是静默。

  复用 `@/directives/copy` 导出的 `copyTextToClipboard`，不另起一套剪贴板口径。
  命中区 28×28 可见 + `::after` 扩到 40×40（design.md「紧凑工具条按钮」，
  禁止用 padding 扩命中区）。
-->
<script setup lang="ts">
import { onBeforeUnmount, ref } from "vue";
import { Icon as IconifyIcon } from "@iconify/vue";
import { message } from "@/utils/message";
import { copyTextToClipboard } from "@/directives/copy";

const props = defineProps<{
  /** 要复制的编码。空串时不渲染按钮（不画一个点了没反应的死按钮）。 */
  value: string;
  /** 只读文案前缀：列表行「复制代码」/ 详情页「复制产品代码」 */
  label?: string;
}>();

const copied = ref(false);
let timer: ReturnType<typeof setTimeout> | undefined;

const onClick = async (e: Event) => {
  e.stopPropagation();
  if (!props.value || copied.value) return;
  const ok = await copyTextToClipboard(props.value);
  if (!ok) {
    message("复制失败", { type: "error" });
    return;
  }
  copied.value = true;
  message("已复制编码", { type: "success" });
  if (timer) clearTimeout(timer);
  timer = setTimeout(() => (copied.value = false), 2000);
};

onBeforeUnmount(() => {
  if (timer) clearTimeout(timer);
});
</script>

<template>
  <button
    v-if="value"
    type="button"
    class="copy-code-btn"
    :class="{ 'is-copied': copied }"
    :aria-label="copied ? '已复制编码' : `${label || '复制'} ${value}`"
    :title="copied ? '已复制' : `复制 ${value}`"
    @click="onClick"
    @keydown.enter.stop
    @keydown.space.stop
  >
    <IconifyIcon :icon="copied ? 'lucide:check' : 'lucide:copy'" />
  </button>
</template>

<style scoped>
.copy-code-btn {
  position: relative;
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  padding: 0;
  color: var(--text-tertiary-ink);
  cursor: pointer;
  background: transparent;
  border: 0;
  border-radius: var(--radius-button);
  opacity: 0;
  transition:
    opacity 150ms ease,
    color 150ms ease,
    background-color 150ms ease;
}

/* 40×40 命中区只能用 ::after 扩（design.md 机械约束：padding 会撑大可见圆） */
.copy-code-btn::after {
  position: absolute;
  inset: -11px;
  content: "";
}

.copy-code-btn :deep(svg) {
  width: 12px;
  height: 12px;
}

.product-cell:hover .copy-code-btn,
.product-row:hover .copy-code-btn,
.is-row-hovered .copy-code-btn,
.copy-code-btn:focus-visible,
.copy-code-btn.is-copied {
  opacity: 1;
}

.copy-code-btn:hover,
.copy-code-btn:focus-visible {
  color: var(--brand-700);
  background-color: var(--brand-100);
}

.copy-code-btn.is-copied {
  color: var(--color-success-ink, var(--text-secondary));
}

.copy-code-btn:focus-visible {
  outline: 1px solid var(--brand-400);
  outline-offset: 1px;
}

@media (hover: none) {
  .copy-code-btn {
    opacity: 1;
  }
}
</style>
