<!--
  消息动作条（#3757 P0 复制；#3758 P1 赞踩反馈；#3760 P2 重新生成）。
  独立成组件的理由与 AgentThinkingPanel 相同：AgentMessageItem 已逼近 check_vue_size
  的 400 行门禁，而动作条自带成功态、计时器与反馈提交，塞进去会顶破阈值。
  三个动作都是**就地**反馈（图标变勾 / 按钮置亮），不弹 toast——对话流里的 toast
  会打断阅读。

  「重新生成」只对**最后一条 assistant** 出现（`regeneratable`）：messages 是线性
  轮次，重生成中间那条会让后续轮次成为悬空分支（服务端同样会 400）；思考中禁用
  （`disabled`）——那一轮还没定型，点了没意义。

  赞踩为什么是「互斥切换 + 可撤销 + 幂等提交」：
  - 服务端唯一键是 (user_id, message_id)，同一条消息重复提交只会改那一行；
  - 用户点错了再点另一个 ⇒ 改同一行的取值（不是新增一条），故前端只需维护
    `rating` 这一份就地状态，提交成功后按服务端回填；
  - **再点一次已置亮的那个按钮 = 撤销**（DELETE /api/agent/feedback/，用户 2026-12-19
    「误点一次就没办法撤销了，肯定不行呀」）——回到「未表态」而不是换边；
  - 失败回滚到点之前的值：乐观更新只为了让置亮即时发生，不能把失败也留在界面上；
  - 初始态由父级读回（`preselected`，即 `message.rating`）——刷新 / 回放历史会话后
    按钮照旧亮着（2026-12-19 用户「加上」），键是服务端消息 id 而不是本地渲染 id。

  只对 assistant 消息出赞踩按钮（`feedbackable`）：模型答得对不对是这条反馈要问的事，
  用户自己的提问与错误气泡不该被「点赞」。
-->
<template>
  <div class="msg-actions">
    <button
      class="msg-action"
      type="button"
      :aria-label="copied ? '已复制' : '复制'"
      :title="copied ? '已复制' : '复制'"
      @click="copy"
    >
      <el-icon><component :is="copied ? CircleCheck : CopyDocument" /></el-icon>
    </button>

    <button
      v-if="regeneratable"
      class="msg-action"
      data-action="regenerate"
      type="button"
      aria-label="重新生成"
      title="重新生成"
      :disabled="disabled"
      @click="emit('regenerate')"
    >
      <el-icon><RefreshRight /></el-icon>
    </button>

    <template v-if="feedbackable">
      <button
        class="msg-action msg-action--rate"
        :class="{ 'msg-action--on': rating === 'like' }"
        data-action="feedback-like"
        type="button"
        :aria-label="rating === 'like' ? '已点赞' : '有用'"
        :title="rating === 'like' ? '已点赞，再点一次撤销' : '有用'"
        :aria-pressed="rating === 'like'"
        :disabled="busy"
        @click="rate('like')"
      >
        <svg class="msg-action__svg" viewBox="0 0 24 24" aria-hidden="true">
          <path
            d="M7 10.5 11 4a2 2 0 0 1 2.9 2.3L13 10h5.1a2 2 0 0 1 2 2.3l-1.1 6a2 2 0 0 1-2 1.7H7m0-9.5v9.5m0-9.5H4v9.5h3"
          />
        </svg>
      </button>
      <button
        class="msg-action msg-action--rate"
        :class="{ 'msg-action--on': rating === 'dislike' }"
        data-action="feedback-dislike"
        type="button"
        :aria-label="rating === 'dislike' ? '已点踩' : '没用'"
        :title="rating === 'dislike' ? '已点踩，再点一次撤销' : '没用'"
        :aria-pressed="rating === 'dislike'"
        :disabled="busy"
        @click="rate('dislike')"
      >
        <svg class="msg-action__svg" viewBox="0 0 24 24" aria-hidden="true">
          <path
            d="M17 13.5 13 20a2 2 0 0 1-2.9-2.3L11 14H5.9a2 2 0 0 1-2-2.3l1.1-6A2 2 0 0 1 7 4h10m0 9.5V4m0 9.5h3V4h-3"
          />
        </svg>
      </button>
    </template>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import {
  CircleCheck,
  CopyDocument,
  RefreshRight
} from "@element-plus/icons-vue";
import { ElMessage } from "element-plus";
import { copyTextToClipboard } from "@/directives/copy";
import { submitAgentFeedback, withdrawAgentFeedback } from "@/api/agent";
import type { AgentFeedbackRating } from "@/api/agent";

defineOptions({ name: "AgentMessageActions" });

const props = withDefaults(
  defineProps<{
    /** 复制文本：由父级用 messageToCopyText 生成，口径与屏幕答案一致 */
    text: string;
    /** 是否展示「重新生成」（仅最后一条 assistant 消息） */
    regeneratable?: boolean;
    /** 思考中禁用重新生成（那一轮还没定型） */
    disabled?: boolean;
    /** 消息的服务端 id（#3760/#3758 读回）：反馈唯一键的另一半 */
    messageId?: string;
    /** 当前会话 id：服务端据此做归属校验（他人 / 不存在 404） */
    sessionId?: string | null;
    /** 是否展示赞踩（仅 assistant 消息） */
    feedbackable?: boolean;
    /** 读回的服务端表态（刷新 / 回放历史会话后按钮照旧亮着）；null = 未表态 */
    preselected?: AgentFeedbackRating | null;
  }>(),
  {
    regeneratable: false,
    disabled: false,
    messageId: "",
    sessionId: null,
    feedbackable: false,
    preselected: null
  }
);

const emit = defineEmits<{ (e: "regenerate"): void }>();

const copied = ref(false);
let resetTimer: ReturnType<typeof setTimeout> | undefined;

function copy(): void {
  if (!copyTextToClipboard(props.text)) return;
  copied.value = true;
  if (resetTimer) clearTimeout(resetTimer);
  resetTimer = setTimeout(() => {
    copied.value = false;
  }, 2000);
}

/** 就地反馈态：null = 还没表态（服务端无记录），like / dislike = 已表态 */
const rating = ref<AgentFeedbackRating | null>(props.preselected ?? null);
/** 提交中：防连点（同一按钮连点不该发两次请求） */
const busy = ref(false);

/**
 * 消息换了（同一组件实例被复用）或会话切了 ⇒ 换成那条消息的服务端表态
 * （读回的值；没读过 / 未表态就是 null）。
 *
 * `busy` 期间不覆盖：那一下点击正在飞，读回晚到一步不能把用户刚点的状态弹回去。
 */
watch(
  () => [props.messageId, props.sessionId, props.preselected],
  () => {
    if (busy.value) return;
    rating.value = props.preselected ?? null;
  }
);

async function rate(next: AgentFeedbackRating): Promise<void> {
  if (busy.value || !props.messageId || !props.sessionId) return;
  const previous = rating.value;
  // 再点一次已置亮的那一个 ⇒ 撤销（回到未表态），不是「换边」也不是重复提交
  const undo = previous === next;
  rating.value = undo ? null : next;
  busy.value = true;
  try {
    if (undo) {
      await withdrawAgentFeedback(props.messageId);
    } else {
      await submitAgentFeedback({
        session_id: props.sessionId,
        message_id: props.messageId,
        rating: next
      });
    }
  } catch {
    rating.value = previous;
    ElMessage.error(undo ? "撤销失败，请稍后重试" : "反馈提交失败，请稍后重试");
  } finally {
    busy.value = false;
  }
}

onBeforeUnmount(() => {
  if (resetTimer) clearTimeout(resetTimer);
});
</script>

<style lang="scss" scoped>
.msg-actions {
  display: flex;
  gap: 2px;
  align-items: center;
}

.msg-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  padding: 0;
  color: var(--text-tertiary);
  cursor: pointer;
  background: transparent;
  border: 0;
  border-radius: var(--radius-sm);

  &:hover,
  &:focus-visible {
    color: var(--brand-700);
    background-color: var(--bg-subtle);
  }

  &:focus-visible {
    outline: 1px solid var(--brand-700);
    outline-offset: 1px;
  }

  &:disabled {
    color: var(--text-disabled);
    cursor: default;
    background-color: transparent;
    opacity: 0.6;
  }
}

/* 已表态：置亮到品牌色（互斥——另一个按钮回到常态色） */
.msg-action--on {
  color: var(--brand-700);
  background-color: var(--brand-100);
}

.msg-action__svg {
  width: 15px;
  height: 15px;
  fill: none;
  stroke: currentcolor;
  stroke-width: 1.6;
  stroke-linecap: round;
  stroke-linejoin: round;
}
</style>
