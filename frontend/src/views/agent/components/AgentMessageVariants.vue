<!--
  历史回答分支折叠面板（#3760 重新生成）。

  为什么要单独成组件：`AgentMessageItem.vue` 已 387 行、贴着 check_vue_size 的
  400 行门禁（`scripts/check_vue_size.mjs`），面板 DOM 与样式塞进去就顶破。

  形态取舍（与 AgentThinkingPanel 同一套）：
  - **默认折叠**。当前回答才是答案，旧回答是「上一次怎么答的」——需要对比的人点开；
  - 折叠条是真 `<button>`（键盘可达、`aria-expanded`），展开区 `role="region"`；
  - 数值不带 `v-html`：旧回答是普通文本整段渲染（`white-space: pre-wrap` 保换行），
    与主回答的无块回退态一致。
-->
<template>
  <div class="variants">
    <button
      type="button"
      class="variants__toggle"
      :aria-expanded="open ? 'true' : 'false'"
      @click="open = !open"
    >
      <el-icon class="variants__icon" :class="{ 'variants__icon--open': open }">
        <ArrowRight />
      </el-icon>
      <span>{{ open ? "收起历史回答" : "查看历史回答" }}</span>
      <span class="variants__meta">{{ variants.length }} 个旧版本</span>
    </button>
    <div
      v-show="open"
      class="variants__body"
      role="region"
      aria-label="历史回答"
    >
      <div v-for="(text, i) in variants" :key="i" class="variants__item">
        <span class="variants__tag">第 {{ i + 1 }} 版</span>
        <p class="variants__text">{{ text }}</p>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { ArrowRight } from "@element-plus/icons-vue";

defineOptions({ name: "AgentMessageVariants" });

defineProps<{
  /** 被重新生成替换掉的旧回答（最旧在前，服务端 variants 原样顺序） */
  variants: string[];
}>();

const open = ref(false);
</script>

<style lang="scss" scoped>
.variants {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin-top: var(--space-2);
}

.variants__toggle {
  display: inline-flex;
  gap: var(--space-2);
  align-items: center;
  align-self: flex-start;
  padding: 2px 8px;
  font-size: var(--text-small);
  color: var(--text-tertiary);
  cursor: pointer;
  background: transparent;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);

  &:hover,
  &:focus-visible {
    color: var(--brand-700);
    background-color: var(--bg-subtle);
  }

  &:focus-visible {
    outline: 1px solid var(--brand-700);
    outline-offset: 1px;
  }
}

.variants__icon {
  font-size: var(--text-label);
  transition: transform 0.15s ease;

  &--open {
    transform: rotate(90deg);
  }
}

.variants__meta {
  color: var(--text-tertiary);
}

.variants__body {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding-left: var(--space-3);
  border-left: 2px solid var(--border-subtle);
}

.variants__item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.variants__tag {
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.variants__text {
  margin: 0;
  font-size: var(--text-body);
  line-height: 1.75;
  color: var(--text-secondary);
  overflow-wrap: break-word;
  white-space: pre-wrap;
}
</style>
