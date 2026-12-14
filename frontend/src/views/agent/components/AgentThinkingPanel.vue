<!--
  思考过程折叠面板（#3518）。

  为什么单独成组件：`AgentMessageItem.vue` 已 365 行、组件规模门禁阈值 400 行
  （`scripts/check_vue_size.mjs`），再往里塞面板 DOM 与样式就会顶破。

  形态取舍：
  - **默认折叠**。思考是「过程」不是「答案」，展开后也不该抢正文的视觉权重；
    折叠条本身就是「在跑」的反馈（深度档首字中位 27.7s，此前只能干等）。
  - 默认隐藏而不是默认展示，也因为思考里会出现模型的口径推导（例如把哪几个
    账户算进了合计），普通用户看结论就够了，需要复核的人点开。
  - 「进行中」与「N 字」二选一：流未结束时字数没意义，结束后状态也没意义。

  无障碍：折叠条是真 `<button>`（键盘可达、`aria-expanded` 反映状态）；展开区
  `role="region"` 带名字，读屏能定位到「模型思考过程」这块。
-->
<template>
  <div class="think">
    <button
      type="button"
      class="think__toggle"
      :aria-expanded="open ? 'true' : 'false'"
      @click="toggle"
    >
      <el-icon class="think__icon" :class="{ 'think__icon--open': open }">
        <ArrowRight />
      </el-icon>
      <span>{{ open ? "收起思考过程" : "查看思考过程" }}</span>
      <span class="think__meta">{{ meta }}</span>
    </button>
    <div
      v-show="open"
      ref="bodyRef"
      class="think__body"
      role="region"
      aria-label="模型思考过程"
    >
      {{ text
      }}<span v-if="streaming" class="think__caret" aria-hidden="true" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { ArrowRight } from "@element-plus/icons-vue";

defineOptions({ name: "AgentThinkingPanel" });

const props = withDefaults(
  defineProps<{
    /** 已收到的思考全文（句级累积，已过服务端护栏） */
    text: string;
    /** 本轮是否还在生成（流未结束） */
    streaming?: boolean;
  }>(),
  { streaming: false }
);

const open = ref(false);
const bodyRef = ref<HTMLElement | null>(null);

const meta = computed(() =>
  props.streaming ? "进行中" : `${props.text.length} 字`
);

/**
 * 展开时跟随到底部。
 *
 * 用 `scrollTop = scrollHeight` 而不是锚点：这里的容器就是自身（`overflow-y: auto`），
 * 不存在「找滚动祖先」的歧义——与消息列表的 `scrollIntoView` 是两回事。
 */
async function scrollToEnd(): Promise<void> {
  await nextTick();
  const el = bodyRef.value;
  if (el) el.scrollTop = el.scrollHeight;
}

function toggle(): void {
  open.value = !open.value;
  if (open.value) void scrollToEnd();
}

watch(
  () => props.text,
  () => {
    if (open.value) void scrollToEnd();
  }
);
</script>

<style lang="scss" scoped>
.think {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  width: 100%;
  margin-bottom: var(--space-2);
}

.think__toggle {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  padding: 4px var(--space-2);
  font-size: var(--text-label);
  color: var(--text-tertiary);
  cursor: pointer;
  background-color: var(--bg-soft);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);

  &:hover {
    color: var(--text-secondary);
    border-color: var(--border-default);
  }

  &:focus-visible {
    outline: var(--focus-ring);
    outline-offset: 2px;
  }
}

.think__icon {
  transition: transform 0.15s ease;

  &--open {
    transform: rotate(90deg);
  }
}

.think__meta {
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary);
}

.think__body {
  box-sizing: border-box;
  width: 100%;
  max-height: 240px;
  padding: var(--space-2) var(--space-3);
  margin-top: var(--space-2);
  overflow-y: auto;
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--text-tertiary);
  overflow-wrap: break-word;
  white-space: pre-wrap;
  background-color: var(--bg-subtle);
  border-left: 2px solid var(--border-default);
  border-radius: var(--radius-md);
}

/* 流式光标：只在生成中显示，纯 CSS 闪烁（不引 Emoji） */
.think__caret {
  display: inline-block;
  width: 2px;
  height: 1em;
  margin-left: 2px;
  vertical-align: text-bottom;
  content: "";
  background-color: var(--text-tertiary);
  animation: think-caret 1s steps(2, end) infinite;
}

@keyframes think-caret {
  0%,
  100% {
    opacity: 1;
  }

  50% {
    opacity: 0;
  }
}
</style>
