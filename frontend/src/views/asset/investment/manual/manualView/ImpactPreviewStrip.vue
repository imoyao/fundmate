<script setup lang="ts">
/**
 * 「本次变更」条：把「填表」变成「确认影响」。
 *
 * 数据全部来自后端 `POST /api/positions/preview/`（`usePositionPreview` 拉取）。
 * 为什么不在前端算：预览与提交各算一套，迟早分叉；分叉时用户看到 A、落库是 B，
 * 比没有预览更糟。后端那份是**真跑一遍写路径再回滚**，所以这里的数字就是落库的数字。
 *
 * 三种态：
 * - `valid:false` → 说明**为什么现在还记不进**（超卖、价格超区间），文案与提交被拒同一句；
 * - `valid:true` → 数量变化 + 现金流 + 已实现 + 告警；
 * - 无数据 → 一行极简占位，避免卡片在输入过程中抖动（不渲染空盒子）。
 */
import { computed } from "vue";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import type { PositionPreview } from "@/api/types";
import { summarizeImpact, unitOf } from "./impactPreviewModel";

const props = withDefaults(
  defineProps<{
    preview: PositionPreview | null;
    loading?: boolean;
  }>(),
  { loading: false }
);

const summary = computed(() =>
  props.preview?.valid ? summarizeImpact(props.preview) : null
);

const unit = computed(() => unitOf(props.preview?.position?.asset_type));
</script>

<template>
  <section
    v-if="preview || loading"
    class="impact-strip"
    aria-live="polite"
    aria-label="本次变更预览"
  >
    <!-- 校验未通过：先说为什么，再给不做干预（用户还在输入） -->
    <template v-if="preview && !preview.valid">
      <span class="impact-tag is-warn">待修正</span>
      <span class="impact-error">{{ preview.error }}</span>
    </template>

    <template v-else-if="preview && summary">
      <span class="impact-label">本次变更</span>
      <span class="impact-qty">{{ summary.quantityText }}</span>
      <span
        v-for="line in summary.cashLines"
        :key="line.label"
        class="impact-cash"
      >
        <span class="impact-cash-label">{{ line.label }}</span>
        <MoneyDisplay :value="line.amount" size="sm" hide-color no-mask />
      </span>
      <span v-if="summary.realizedPnl !== null" class="impact-cash">
        <span class="impact-cash-label">已实现</span>
        <MoneyDisplay :value="summary.realizedPnl" size="sm" no-mask />
      </span>
    </template>

    <span v-else class="impact-label">本次变更 · 计算中</span>

    <!-- 告警独占一行：它们不是数字，是「这笔账会怎样」的说明 -->
    <ul v-if="summary && summary.warnings.length" class="impact-warnings">
      <li v-for="msg in summary.warnings" :key="msg">{{ msg }}</li>
    </ul>
  </section>
</template>

<style scoped>
.impact-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 16px;
  align-items: baseline;
  padding: 10px 12px;
  font-size: var(--text-label);
  background-color: var(--bg-soft);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}

.impact-label {
  color: var(--text-tertiary-ink);
}

.impact-qty {
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.impact-cash {
  display: inline-flex;
  gap: 4px;
  align-items: baseline;
}

.impact-cash-label {
  color: var(--text-secondary);
}

.impact-tag {
  padding: 1px 8px;
  font-size: var(--text-label);
  line-height: 1.6;
  border-radius: var(--radius-pill);
}

/* 校验未通过：文字级告警色（底色 --color-warning 白底仅 1.68:1，不能当文字用） */
.impact-tag.is-warn {
  color: var(--color-warning-ink);
  background-color: var(--color-warning-20);
}

.impact-error {
  flex: 1;
  min-width: 0;
  color: var(--color-warning-ink);
}

.impact-warnings {
  display: flex;
  flex-basis: 100%;
  flex-direction: column;
  gap: 4px;
  color: var(--text-secondary);
}

.impact-warnings > li {
  position: relative;
  padding-left: 14px;
}

.impact-warnings > li::before {
  position: absolute;
  top: 0.55em;
  left: 4px;
  width: 4px;
  height: 4px;
  content: "";
  background-color: var(--color-warning-fill);
  border-radius: 50%;
}
</style>
