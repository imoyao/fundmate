<!--
  能力卡（单个）：点即问；inline 能力先就地填标的再发（#3743）。

  参数补齐纪律：发出去的问题必须参数齐全，绝不让 Agent 在对话里反问「查哪只基金」。
  - arg_mode=none：点整卡 → emit 派生问句（deriveAsk），直接跑完；
  - arg_mode=inline：点卡片展开一个 6 位代码输入行，填合法后点「问」→ emit 带码问句；
    校验不通过将禁用发送，畸形输入进不了对话。

  从后端单一真源渲染（cap 来自 GET /api/agent/capabilities/），不在本组件维护能力名。
-->
<template>
  <div class="chat-cap-wrap">
    <button
      type="button"
      class="chat-cap"
      :class="{ 'chat-cap--primary': primary }"
      :data-cap="cap.key"
      data-action="ask-capability"
      :aria-expanded="needsInline ? (inlineOpen ? 'true' : 'false') : undefined"
      @click="onCardClick"
    >
      <el-icon
        class="chat-cap__icon"
        :class="{ 'chat-cap__icon--primary': primary }"
        aria-hidden="true"
      >
        <component :is="iconComponent" />
      </el-icon>

      <span class="chat-cap__body">
        <span
          class="chat-cap__label"
          :class="{ 'chat-cap__label--primary': primary }"
        >
          {{ cap.label }}
          <span v-if="cap.is_new" class="chat-cap__new">新</span>
        </span>
        <span class="chat-cap__hint">{{ cap.hint }}</span>
      </span>

      <el-icon v-if="primary" class="chat-cap__go" aria-hidden="true">
        <ArrowRight />
      </el-icon>
    </button>

    <!-- inline 填参行：只在点开需标的能力时出现；校验通过才允许发送 -->
    <div v-if="needsInline && inlineOpen" class="chat-cap__inline">
      <el-input
        v-model="symbol"
        class="chat-cap__inline-input"
        :placeholder="symbolPlaceholder"
        :maxlength="12"
        @keydown.enter="onAskInline"
      />
      <el-button
        type="primary"
        size="small"
        :disabled="!symbolValid"
        @click="onAskInline"
      >
        问
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import {
  ArrowRight,
  Coin,
  Connection,
  DataAnalysis,
  Grid,
  Sunny,
  Wallet
} from "@element-plus/icons-vue";
import type { AgentCapability } from "@/api/agent";
import { deriveAsk, iconOf, isValidSymbol } from "../capabilityModel";

defineOptions({ name: "AgentCapabilityCard" });

const props = defineProps<{
  cap: AgentCapability;
  primary?: boolean;
}>();

const emit = defineEmits<{
  (e: "ask", question: string, key: string): void;
}>();

const ICONS: Record<string, unknown> = {
  Wallet,
  Coin,
  Sunny,
  DataAnalysis,
  Connection,
  Grid
};

const iconComponent = computed(() => ICONS[iconOf(props.cap)] ?? Grid);
const needsInline = computed(() => props.cap.arg_mode === "inline");
const inlineOpen = ref(false);
const symbol = ref("");

const symbolValid = computed(() => isValidSymbol(symbol.value));
const symbolPlaceholder = computed(() =>
  props.cap.arg_schema?.symbol === "mgr_code"
    ? "基金经理代码（MGR_…）"
    : "6 位基金代码，如 110011"
);

function onCardClick(): void {
  if (needsInline.value) {
    inlineOpen.value = !inlineOpen.value;
    return;
  }
  // 零参数 / Skill：派生问句直接发，参数已在进入对话前齐全
  emit("ask", deriveAsk(props.cap), props.cap.key);
}

function onAskInline(): void {
  if (!symbolValid.value) return;
  const question = deriveAsk(props.cap, symbol.value.trim());
  if (!question) return;
  inlineOpen.value = false;
  symbol.value = "";
  emit("ask", question, props.cap.key);
}
</script>

<style lang="scss" scoped>
.chat-cap-wrap {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);

  /* grid 项默认 stretch，外层行高取同排最高的卡；wrap 吃满行高后，下面的
     按钮 flex:1 才能把「边框盒」拉到同一高度。少这一句时 hint 行数不同的卡
     底边参差（2026-12-18 用户问「卡片高度完全由内容撑起会很糟」的那一幕）。 */
  height: 100%;
}

.chat-cap {
  display: flex;
  flex: 1 1 auto;
  gap: var(--space-3);
  align-items: flex-start;
  width: 100%;
  padding: 12px 14px;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  background-color: transparent;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  transition:
    background-color 0.15s ease,
    border-color 0.15s ease;

  &:hover {
    background-color: var(--bg-soft);
    border-color: var(--text-tertiary);
  }

  &:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
}

.chat-cap--primary {
  align-items: center;
  padding: var(--space-3) var(--space-4);
  background-color: var(--bg-card);

  &:hover {
    background-color: var(--bg-card);
    border-color: var(--brand-700);
  }
}

.chat-cap__icon {
  flex: 0 0 auto;
  margin-top: 2px;
  font-size: var(--text-body);
  color: var(--brand-700);
}

.chat-cap__icon--primary {
  margin-top: 0;
  font-size: var(--text-heading);
}

.chat-cap__body {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 0;
}

.chat-cap__label {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.chat-cap__label--primary {
  font-size: var(--text-body);
}

.chat-cap__new {
  padding: 1px 6px;
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--brand-700);
  background-color: var(--bg-soft);
  border-radius: var(--radius-sm);
}

.chat-cap__hint {
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

.chat-cap__go {
  flex: 0 0 auto;
  margin-left: auto;
  font-size: var(--text-small);
  color: var(--text-tertiary);
}

.chat-cap__inline {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  padding: var(--space-2);
  background-color: var(--bg-soft);
  border-radius: var(--radius-md);
}

.chat-cap__inline-input {
  flex: 1;
  min-width: 0;
}
</style>
