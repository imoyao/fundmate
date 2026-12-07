<script setup lang="ts">
/**
 * 区块小标题：`1 · 交易账户`。
 *
 * 这一页原本是四段无标题的纵向堆叠，块与块之间只有 32px 空白——读者看不出
 * 「这一组是什么」，也看不出「我填到第几步」。标题的作用是把空白变成**结构**，
 * 不是装饰：它让「账户 → 操作 → 填写」这条顺序可读。
 *
 * 数字与文字之间用一个点分隔，而不是「步骤条」：这是同一页内的三段上下文，
 * 不是需要等待的流程（没有「上一步」按钮，也不该暗示有）。
 */
withDefaults(
  defineProps<{
    /** 序号：1 / 2 / 3 */
    index: number;
    title: string;
    /** 必填标记：与 el-form 的星号同义，故 `aria-hidden`，必填性由控件的 aria-required 承担 */
    required?: boolean;
  }>(),
  { required: false }
);
</script>

<template>
  <div class="section-title">
    <span class="section-index">{{ index }}</span>
    <span class="section-dot" aria-hidden="true">·</span>
    <span class="section-text">{{ title }}</span>
    <span v-if="required" class="section-required" aria-hidden="true">*</span>
    <slot />
  </div>
</template>

<style scoped>
.section-title {
  display: flex;
  gap: 6px;
  align-items: baseline;
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-tertiary-ink);
}

.section-index {
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.section-text {
  color: var(--text-secondary);
}

.section-required {
  color: var(--color-danger);
}
</style>
