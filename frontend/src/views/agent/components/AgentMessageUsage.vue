<!--
  单条消息的用量小字（#3759）：「本轮 X tokens · 本次会话 Y tokens」。

  为什么单独成组件：`AgentMessageItem.vue` 已贴着 400 行规模闸门（`check_vue_size`），
  再往模板 / script / style 各塞几行就超阈。这一块是**纯展示**（无交互、无状态），
  拆出来既守住了规模闸门，也让「有无数据」这条判据收在一个地方。

  无数据时**整个组件都不渲染**（v-if 在外层）：不显示 0——「本轮 0 token」与
  「这一轮没有用量数据」是两件事。
-->
<template>
  <p class="msg__usage">{{ text }}</p>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { usageNoteText } from "../agentChatFormat";
import type { AgentTurnUsage } from "@/api/agent";

defineOptions({ name: "AgentMessageUsage" });

const props = defineProps<{
  /** 本轮用量；缺省即「没有数据」→ 渲染空串 */
  usage?: AgentTurnUsage;
  /** 当前会话累计 token；缺省时只显示本轮 */
  sessionTokens?: number;
}>();

const text = computed(() => usageNoteText(props.usage, props.sessionTokens));
</script>

<style lang="scss" scoped>
/* 等宽数字 + 弱化色，贴消息底部不抢正文 */
.msg__usage {
  margin: 2px 0 0;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary);
}
</style>
