<script setup lang="ts">
/**
 * 「经理透视」单栏的占位块：空态 / 待取数 / 未连接三种情况共用。
 *
 * 抽出来的原因有两个：
 * - `ManagerScore.vue` 顶着 400 行硬上限（`scripts/check_vue_size.mjs`），
 *   两栏各自一段一模一样的占位结构 + 样式会把它顶穿；
 * - 「文案居中、链接落到文案下方」是用户 2026-12-23 明确要求的形态，收在一处才不会被
 *   某一栏改回去（此前 `space-between` 把一句话顶在左上角，看着像渲染坏了）。
 */
defineProps<{
  text: string;
  /** 仍在后台向上游取数：只换语义色，不显示成「暂无数据」 */
  pending?: boolean;
  /** 有值才渲染链接（「去连接」） */
  linkTo?: string;
  linkText?: string;
}>();
</script>

<template>
  <div class="mgr-gate">
    <p class="mgr-gate__text" :class="{ 'mgr-gate__text--pending': pending }">
      {{ text }}
    </p>
    <router-link v-if="linkTo" class="mgr-gate__link" :to="linkTo">
      {{ linkText }}
    </router-link>
  </div>
</template>

<style scoped lang="scss">
.mgr-gate {
  display: flex;
  flex-flow: column wrap;
  gap: var(--space-2);
  align-items: center;
  justify-content: center;

  /* 空态不需要占满一屏：96px 够放两行文案 + 一个链接 */
  min-height: 96px;
  text-align: center;

  &__text {
    margin: 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-secondary);
  }

  &__text--pending {
    color: var(--text-tertiary-ink);
  }

  &__link {
    padding: 0 var(--space-2);
    font-size: var(--text-label);
    line-height: 22px;
    color: var(--brand-ink);
    text-decoration: none;
    background: var(--brand-100);
    border-radius: var(--radius-pill);

    &:hover {
      background: var(--brand-200, var(--brand-100));
    }

    &:focus-visible {
      outline: 2px solid var(--brand-700);
      outline-offset: 2px;
    }
  }
}
</style>
