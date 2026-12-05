<template>
  <!--
    人话指标名 + 展开解释（PRD 4.3）。

    移动端没有 hover，所以**统一用点击切换**（不用 hover、不用长按）：长按会触发系统
    文本选择，点击切换是唯一在手机与桌面上行为一致的方式。
    按钮带 `aria-expanded`，读屏能播报展开态。
  -->
  <span class="metric-label">
    <span class="metric-label__name">{{ label }}</span>
    <button
      v-if="explain"
      type="button"
      class="metric-label__toggle"
      :aria-expanded="expanded"
      :aria-label="toggleAriaLabel"
      @click="toggle"
    >
      <span aria-hidden="true">?</span>
    </button>
    <span v-if="explain && expanded" class="metric-label__explain">{{
      explain
    }}</span>
  </span>
</template>

<script setup lang="ts">
/**
 * 指标名 + 点击展开解释。
 *
 * 为什么解释放在 DOM 里而不是 `el-tooltip`：tooltip 在触屏上要么不出现、要么需要
 * 长按，且内容对读屏不可达。这里就是一个按钮 + 一段同时出现在无障碍树里的文字。
 */
import { ref } from "vue";

defineOptions({ name: "MetricLabel" });

withDefaults(
  defineProps<{
    /** 人话显示名（来自 `diagnosisModel.ts` 的常量，组件不拼文案） */
    label: string;
    /** 一句可复算的口径解释（≤40 字）；空串 = 不渲染展开按钮 */
    explain?: string;
    /** 读屏播报用的动作描述（同页多组指标时需要区分） */
    toggleAriaLabel?: string;
  }>(),
  { explain: "", toggleAriaLabel: "查看口径说明" }
);

const expanded = ref(false);

function toggle(): void {
  expanded.value = !expanded.value;
}
</script>

<style lang="scss" scoped>
.metric-label {
  display: inline-flex;
  flex-wrap: wrap;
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

/* 解释独占一行：指标名与数值要保持同行，解释折行不影响对齐 */
.metric-label__explain {
  flex: 1 1 100%;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}
</style>
