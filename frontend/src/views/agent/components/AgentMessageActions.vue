<!--
  消息动作条（#3757 P0）：目前只有「复制」。
  独立成组件的理由与 AgentThinkingPanel 相同：AgentMessageItem 已逼近 check_vue_size
  的 400 行门禁，而动作条自带成功态与计时器，塞进去会顶破阈值。
  反馈是**就地**的（图标短暂变勾），不弹 toast——对话流里的 toast 会打断阅读。
-->
<template>
  <button
    class="msg-action"
    type="button"
    :aria-label="copied ? '已复制' : '复制'"
    :title="copied ? '已复制' : '复制'"
    @click="copy"
  >
    <el-icon><component :is="copied ? CircleCheck : CopyDocument" /></el-icon>
  </button>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref } from "vue";
import { CircleCheck, CopyDocument } from "@element-plus/icons-vue";
import { copyTextToClipboard } from "@/directives/copy";

defineOptions({ name: "AgentMessageActions" });

const props = defineProps<{
  /** 复制文本：由父级用 messageToCopyText 生成，口径与屏幕答案一致 */
  text: string;
}>();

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
}
</style>
