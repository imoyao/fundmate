<!--
  OverviewDiagnosisStrip · 概览卡底部「基金诊断」条（2027-01 首屏重构）

  - 一句话结论上首屏，入口降噪为文字链「查看五维诊断 →」，不再用红框卡片抢
    净值的视觉权重，也不放向下箭头（会被读成「展开」）；
  - 只负责滚动到同页 `#nav-diagnosis`，不跳路由；遵循 prefers-reduced-motion；
  - 样本不足 3 个维度时父级整条不渲染（空入口比没有入口更糟）。
-->
<script setup lang="ts">
import { IconifyIconOffline } from "@/components/ReIcon";

defineProps<{
  conclusion: string;
}>();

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
  <div class="ov-diag">
    <span class="ov-diag__label">
      <IconifyIconOffline icon="ep:data-analysis" aria-hidden="true" />
      基金诊断
    </span>
    <p class="ov-diag__text">{{ conclusion }}</p>
    <button type="button" class="ov-diag__link" @click="goDiagnosis">
      查看五维诊断
      <IconifyIconOffline icon="ep:right" aria-hidden="true" />
    </button>
  </div>
</template>

<style scoped>
@use "@/style/breakpoints" as bp;

.ov-diag {
  display: flex;
  gap: 10px;
  align-items: center;
  padding: 12px var(--space-standard);
  background: var(--bg-subtle);
  border-top: 1px solid var(--divider-default);
}

.ov-diag__label {
  display: inline-flex;
  flex: none;
  gap: 6px;
  align-items: center;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
}

.ov-diag__label :deep(svg) {
  color: var(--brand-ink);
}

.ov-diag__text {
  flex: 1;
  min-width: 0;
  margin: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
  white-space: nowrap;
}

.ov-diag__link {
  display: inline-flex;
  flex: none;
  gap: 4px;
  align-items: center;
  padding: 2px 4px;
  font-family: inherit;
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--brand-ink);
  cursor: pointer;
  background: none;
  border: 0;
  border-radius: var(--radius-sm);
}

.ov-diag__link:hover {
  text-decoration: underline;
  text-underline-offset: 2px;
}

.ov-diag__link:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}

@include bp.below("md") {
  .ov-diag {
    flex-wrap: wrap;
    row-gap: 6px;
  }

  .ov-diag__text {
    flex-basis: 100%;
    order: 3;
    overflow: visible;
    white-space: normal;
  }

  .ov-diag__link {
    margin-left: auto;
  }
}

@include bp.below("sm") {
  .ov-diag {
    padding: 10px var(--space-compact);
  }
}
</style>
