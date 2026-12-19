<!--
  消息底部的「历史回答 + 动作条」组合（#3760；动作条含 #3757 复制 / #3758 赞踩 / #3760 重新生成）。

  为什么合成一个组件：`AgentMessageItem.vue` 已 387 行、贴着 check_vue_size 的 400 行
  门禁；两件事都挂在同一条消息的底部、拿的是同一份 message，合成一处既不顶破门禁，
  也不必让父级各传一次 props。

  顺序即阅读顺序：**旧回答（折叠）在上、动作条在下**——动作条的「重新生成」作用的是
  当前回答，摆在新旧两段之间会让人误以为它只管上一版。
-->
<template>
  <div class="msg-foot">
    <AgentMessageVariants v-if="variants.length" :variants="variants" />
    <AgentMessageActions
      :text="copyText"
      :regeneratable="regeneratable"
      :disabled="disabled"
      :message-id="feedbackKey"
      :session-id="sessionId"
      :feedbackable="feedbackable"
      :preselected="message.rating ?? null"
      @regenerate="emit('regenerate')"
    />
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { messageToCopyText } from "../agentChatFormat";
import type { ChatMessage } from "../agentChatFormat";
import AgentMessageActions from "./AgentMessageActions.vue";
import AgentMessageVariants from "./AgentMessageVariants.vue";

defineOptions({ name: "AgentMessageFooter" });

const props = withDefaults(
  defineProps<{
    message: ChatMessage;
    /** 是否展示「重新生成」（仅最后一条 assistant 消息） */
    regeneratable?: boolean;
    /** 思考中禁用重新生成 */
    disabled?: boolean;
    /** 所属会话 id（#3758）：反馈提交要带它做归属校验 */
    sessionId?: string | null;
    /** 是否展示赞踩（仅 assistant 消息） */
    feedbackable?: boolean;
  }>(),
  {
    regeneratable: false,
    disabled: false,
    sessionId: null,
    feedbackable: false
  }
);

const emit = defineEmits<{ (e: "regenerate"): void }>();

/**
 * 赞踩的服务端键（#3758 读回）：取**服务端**消息 id（`serverId`），不是本地渲染 id——
 * 本地 id 每次回放都会重新发一个，拿它当键「刷新后回填」就永远对不上。
 * 服务端 id 缺省（取消轮 / 0 服务端 id 的历史数据）时回落本地 id：那种消息读不回，
 * 但当场点赞踩仍然要能用。
 */
const feedbackKey = computed(() =>
  props.message.serverId ? props.message.serverId : props.message.id
);

/** 剪贴板口径与渲染口径同源（表格/指标/thinking 的取舍都在纯函数里） */
const copyText = computed(() => messageToCopyText(props.message));
/** 历史回答（#3760）：被重新生成替换掉的旧回答，最旧在前 */
const variants = computed(() => props.message.variants ?? []);
</script>

<style lang="scss" scoped>
.msg-foot {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  width: 100%;
  margin-top: var(--space-2);
}
</style>
