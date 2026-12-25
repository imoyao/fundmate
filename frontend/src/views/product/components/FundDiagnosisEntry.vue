<script setup lang="ts">
import { IconifyIconOffline } from "@/components/ReIcon";

/**
 * 首屏识别卡里的「基金诊断」入口（#1968）。
 *
 * 只负责定位到同页 `#nav-diagnosis` 诊断卡，不跳路由；用户滚动到诊断卡后
 * 即可看到五维雷达与结论。滚动遵循 `prefers-reduced-motion`。
 */
function goDiagnosis(): void {
  const target = document.getElementById("nav-diagnosis");
  if (!target) return;
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  target.scrollIntoView({
    behavior: reduce ? "auto" : "smooth",
    block: "start"
  });
}
</script>

<template>
  <button type="button" class="diagnosis-entry" @click="goDiagnosis">
    <span class="diagnosis-entry__icon" aria-hidden="true">
      <IconifyIconOffline icon="ep:data-analysis" />
    </span>
    <span class="diagnosis-entry__text">
      <span class="diagnosis-entry__title">基金诊断</span>
      <span class="diagnosis-entry__hint">五维雷达 · 一句话结论</span>
    </span>
    <IconifyIconOffline
      icon="ep:arrow-down"
      class="diagnosis-entry__arrow"
      aria-hidden="true"
    />
  </button>
</template>

<style scoped>
.diagnosis-entry {
  display: inline-flex;
  gap: var(--space-2);
  align-items: center;
  padding: var(--space-2) var(--space-3);
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  background: var(--brand-100);
  border: 1px solid var(--brand-400);
  border-radius: var(--radius-md);
  transition:
    background-color 150ms ease,
    border-color 150ms ease;
}

.diagnosis-entry:hover {
  background: var(--brand-200);
  border-color: var(--brand-500);
}

.diagnosis-entry:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}

.diagnosis-entry__icon {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  font-size: var(--text-body);
  color: var(--brand-ink);
  background: var(--bg-card);
  border-radius: var(--radius-pill);
}

.diagnosis-entry__text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.diagnosis-entry__title {
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--brand-ink);
}

.diagnosis-entry__hint {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.diagnosis-entry__arrow {
  flex: none;
  color: var(--brand-ink);
}
</style>
