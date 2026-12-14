<template>
  <!--
    人话指标名 + 浮层解释（2026-12-10 重设计，设计文档 §3.3）。

    旧实现把解释用 `flex: 1 1 100%` 渲染在布局流里，展开即把同行后续项与下方
    内容整体挤下去（真机「点击后错位」的根因）——新实现改为 **Teleport 浮层**：
    `position: fixed` 锚定按钮，脱离文档流，展开不推挤任何内容。

    交互判据（符合人类使用直觉）：
    - 统一**点击切换**（移动端没有 hover；长按会触发系统文本选择，不用）；
    - 打开即独占：同页多个 "?" 同时只开一个（模块级单例）；
    - 关闭三通道：Escape / 点击浮层外 / 滚动（capture 捕获任何容器的滚动）；
    - 按钮带 `aria-expanded` / `aria-controls`，浮层 `role="tooltip"`，读屏可达。
  -->
  <span class="metric-label">
    <span class="metric-label__name">{{ label }}</span>
    <button
      v-if="explain"
      ref="btnRef"
      type="button"
      class="metric-label__toggle"
      :aria-expanded="expanded"
      :aria-controls="expanded ? popoverId : undefined"
      :aria-label="toggleAriaLabel"
      @click="toggle"
    >
      <span aria-hidden="true">?</span>
    </button>
    <Teleport to="body">
      <div
        v-if="explain && expanded"
        :id="popoverId"
        ref="popRef"
        role="tooltip"
        class="metric-popover"
        :style="popStyle"
      >
        <p class="metric-popover__explain">{{ explain }}</p>
        <p v-if="explainNote" class="metric-popover__note">{{ explainNote }}</p>
      </div>
    </Teleport>
  </span>
</template>

<script setup lang="ts">
/**
 * 指标名 + 点击展开浮层解释。
 *
 * 为什么解释浮在 body 而不是行内：诊断列表容器有 `overflow-y: auto`，
 * 行内浮层会被裁剪；布局流内展开则会引起整页错位（2026-12-10 用户实证）。
 * `position: fixed` + 按钮锚点定位是唯一同时避开裁剪与 reflow 的形态。
 */
import { nextTick, onBeforeUnmount, ref } from "vue";

defineOptions({ name: "MetricLabel" });

withDefaults(
  defineProps<{
    /** 人话显示名（来自 `diagnosisModel.ts` 的常量，组件不拼文案） */
    label: string;
    /** 一句可复算的口径解释；空串 = 不渲染展开按钮 */
    explain?: string;
    /** 动态注记行（如「基准日 2026-12-10 净值」）；空串 = 不渲染 */
    explainNote?: string;
    /** 读屏播报用的动作描述（同页多组指标时需要区分） */
    toggleAriaLabel?: string;
  }>(),
  { explain: "", explainNote: "", toggleAriaLabel: "查看口径说明" }
);

/** 模块级单例：同页只允许一个浮层开着，打开新的先关旧的 */
let closeActive: (() => void) | null = null;
let uid = 0;

const btnRef = ref<HTMLButtonElement | null>(null);
const popRef = ref<HTMLDivElement | null>(null);
const expanded = ref(false);
const popStyle = ref<{ left: string; top: string; maxWidth: string }>({
  left: "0px",
  top: "0px",
  maxWidth: "320px"
});
const popoverId = `metric-popover-${++uid}`;

function position(): void {
  const btn = btnRef.value;
  const pop = popRef.value;
  if (!btn || !pop) return;
  const rect = btn.getBoundingClientRect();
  const width = Math.min(320, window.innerWidth - 16);
  const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
  let top = rect.bottom + 6;
  const height = pop.offsetHeight;
  // 底边放不下且上方放得下 → 翻转到按钮上方
  if (top + height > window.innerHeight - 8 && rect.top - height - 6 > 8) {
    top = rect.top - height - 6;
  }
  popStyle.value = {
    left: `${Math.round(left)}px`,
    top: `${Math.round(top)}px`,
    maxWidth: `${width}px`
  };
}

function close(): void {
  if (!expanded.value) return;
  expanded.value = false;
  document.removeEventListener("pointerdown", onOutside, true);
  document.removeEventListener("keydown", onEscape, true);
  window.removeEventListener("scroll", onCloseScroll, true);
  if (closeActive === close) closeActive = null;
}

function onOutside(event: PointerEvent): void {
  const target = event.target as Node | null;
  if (!target) return;
  if (popRef.value?.contains(target) || btnRef.value?.contains(target)) return;
  close();
}

function onEscape(event: KeyboardEvent): void {
  if (event.key === "Escape") close();
}

function onCloseScroll(): void {
  // 滚动即关：浮层不跟着锚点跑，移动端上「内容滚走、气泡钉在原地」最反直觉
  close();
}

function toggle(): void {
  if (expanded.value) {
    close();
    return;
  }
  closeActive?.();
  const btn = btnRef.value;
  if (btn) {
    const rect = btn.getBoundingClientRect();
    popStyle.value = {
      left: `${Math.round(Math.max(8, Math.min(rect.left, window.innerWidth - 328)))}px`,
      top: `${Math.round(rect.bottom + 6)}px`,
      maxWidth: `${Math.min(320, window.innerWidth - 16)}px`
    };
  }
  expanded.value = true;
  closeActive = close;
  document.addEventListener("pointerdown", onOutside, true);
  document.addEventListener("keydown", onEscape, true);
  window.addEventListener("scroll", onCloseScroll, {
    capture: true,
    passive: true
  });
  void nextTick(position);
}

onBeforeUnmount(close);
</script>

<style lang="scss" scoped>
.metric-label {
  display: inline-flex;
  gap: var(--space-1);
  align-items: baseline;
}

.metric-label__name {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.metric-label__toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  height: 14px;
  padding: 0;
  font-size: var(--text-label);
  line-height: 1;
  color: var(--text-tertiary-ink);
  cursor: pointer;
  background: var(--bg-muted);
  border: none;
  border-radius: 50%;

  &[aria-expanded="true"] {
    color: var(--brand-ink);
    background: var(--color-primary-20);
  }
}

/* 浮层本体：Teleport 到 body，fixed 定位，脱离布局流（scoped 对 Teleport 子树同样生效） */
.metric-popover {
  position: fixed;
  z-index: 1000;
  padding: var(--space-2) var(--space-3);
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-popover);
}

.metric-popover__explain {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.metric-popover__note {
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}
</style>
