<!--
  输入时浮现的能力 chip 行（#3744）：最多 3 个，点击即走 #3743 的 ask 路径。

  复用纪律：本组件**不自己处理点击**，直接渲染 AgentCapabilityCard 并把 ask 原样
  透传出去——因此 none 点即发、inline 就地填参、Skill 分析框架，全部与空态目录 /
  抽屉共用同一套逻辑（改一处三处生效，不漂移）。

  布局：浮在输入胶囊上方，横向 chip 行；空 / pending 时父层不渲染本组件。
  chip 是 button，键盘可达（卡片自带 focus-visible 环），不抢输入框焦点。
-->
<template>
  <div class="cap-suggest" role="region" aria-label="根据输入推荐的能力">
    <span class="cap-suggest__label">你可能想问</span>
    <div class="cap-suggest__row">
      <AgentCapabilityCard
        v-for="cap in suggestions"
        :key="cap.key"
        :cap="cap"
        class="cap-suggest__chip"
        @ask="onAsk"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import AgentCapabilityCard from "./AgentCapabilityCard.vue";
import type { AgentCapability } from "@/api/agent";

defineOptions({ name: "AgentCapabilitySuggestions" });

const props = defineProps<{
  suggestions: readonly AgentCapability[];
}>();

const emit = defineEmits<{
  /** 与 #3743 抽屉 / 空态目录同一 emit：question 已由卡片按 arg_mode 派生齐全 */
  (e: "ask", question: string, key: string): void;
}>();

function onAsk(question: string, key: string): void {
  emit("ask", question, key);
}
</script>

<style lang="scss" scoped>
.cap-suggest {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-2) var(--space-3);
  background-color: var(--bg-soft);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}

.cap-suggest__label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.cap-suggest__row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

/* 浮现 chip 用紧凑卡：卡片本体逻辑/emit 全保留，仅把大卡的 body 收成一行。
   inline 填参展开时仍复用卡片的 .chat-cap__inline，不受这里影响。 */
.cap-suggest__chip {
  :deep(.chat-cap) {
    padding: 6px 10px;
    border-radius: var(--radius-pill);
  }

  :deep(.chat-cap__hint) {
    display: none;
  }

  :deep(.chat-cap__label) {
    font-size: var(--text-label);
  }

  :deep(.chat-cap__icon) {
    margin-top: 0;
  }
}
</style>
