<!--
  消息动作条（#3757 P0 复制；#3760 P2 重新生成）。
  独立成组件的理由与 AgentThinkingPanel 相同：AgentMessageItem 已逼近 check_vue_size
  的 400 行门禁，而动作条自带成功态与计时器，塞进去会顶破阈值。
  反馈是**就地**的（图标短暂变勾），不弹 toast——对话流里的 toast 会打断阅读。

  「重新生成」只对**最后一条 assistant** 出现（`regeneratable`）：messages 是线性
  轮次，重生成中间那条会让后续轮次成为悬空分支（服务端同样会 400）；思考中禁用
  （`disabled`）——那一轮还没定型，点了没意义。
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
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref } from "vue";
import {
  CircleCheck,
  CopyDocument,
  RefreshRight
} from "@element-plus/icons-vue";
import { copyTextToClipboard } from "@/directives/copy";

defineOptions({ name: "AgentMessageActions" });

const props = withDefaults(
  defineProps<{
    /** 复制文本：由父级用 messageToCopyText 生成，口径与屏幕答案一致 */
    text: string;
    /** 是否展示「重新生成」（仅最后一条 assistant 消息） */
    regeneratable?: boolean;
    /** 思考中禁用重新生成（那一轮还没定型） */
    disabled?: boolean;
  }>(),
  { regeneratable: false, disabled: false }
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
  }
}
</style>
