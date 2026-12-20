<!--
  能力卡（单个）：点即问；inline / text 能力先就地填参再发（#3743、2026-12-20 槽位化）。

  参数补齐纪律：发出去的问题必须参数齐全，绝不让 Agent 在对话里反问「查哪只基金」。
  - arg_mode=none：点整卡 → emit 派生问句（deriveAsk），直接跑完；
  - arg_mode=inline：展开输入框，**名称或代码都收**（旧实现只认 6 位码，输入名称就禁用
    发送，用户被自己的输入挡在门外）；换码与多候选由后端解析层负责；
  - arg_mode=text：展开普通输入框（宏观/搜索类工具的必填参数是自由文本），
    占位符取后端给的参数说明，用户输入原文即问句。

  需连接但还没连的能力（#1679）：卡片**不隐藏**（隐藏 = 用户不知道有这能力 = 不会去连），
  但点击不发问句——改成「去连接 <服务名>」入口，跳数据连接页并带 ?provider= 直达该卡。
  判据全在后端字段（requires_connection / connected），前端不猜哪个能力要授权。

  从后端单一真源渲染（cap 来自 GET /api/agent/capabilities/），不在本组件维护能力名。
-->
<template>
  <div class="chat-cap-wrap">
    <button
      type="button"
      class="chat-cap"
      :class="{ 'chat-cap--primary': primary, 'chat-cap--locked': locked }"
      :data-cap="cap.key"
      :data-action="locked ? 'connect-capability' : 'ask-capability'"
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
          <span v-if="locked" class="chat-cap__locked">{{ lockLabel }}</span>
          <span v-if="cap.provider_name" class="chat-cap__provider">{{
            cap.provider_name
          }}</span>
        </span>
        <span class="chat-cap__hint">{{ cap.hint }}</span>
      </span>

      <el-icon v-if="primary" class="chat-cap__go" aria-hidden="true">
        <ArrowRight />
      </el-icon>
    </button>

    <!-- 就地填参行：只在点开需标的/需文本的能力时出现；有内容即可发送（不校验格式） -->
    <div v-if="needsInline && inlineOpen" class="chat-cap__inline">
      <el-input
        v-model="symbol"
        class="chat-cap__inline-input"
        :placeholder="inputPlaceholder"
        :maxlength="inputMaxlength"
        @keydown.enter="onAskInline"
      />
      <el-button
        type="primary"
        size="small"
        :disabled="!canSendNow"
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
import { useRouter } from "vue-router";
import type { AgentCapability } from "@/api/agent";
import {
  canSend,
  connectLabel,
  connectPath,
  deriveAsk,
  iconOf,
  inputSpecOf,
  needsConnection
} from "../capabilityModel";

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

const router = useRouter();
const iconComponent = computed(() => ICONS[iconOf(props.cap)] ?? Grid);
const needsInline = computed(
  () => props.cap.arg_mode === "inline" || props.cap.arg_mode === "text"
);
/** 需连接但未连接：点击改为「去连接」，不发问句（发了只会拿回一句引导） */
const locked = computed(() => needsConnection(props.cap));
const lockLabel = computed(() => connectLabel(props.cap));
const inlineOpen = ref(false);
const symbol = ref("");

const spec = computed(() => inputSpecOf(props.cap));
const inputPlaceholder = computed(() => spec.value.placeholder);
const inputMaxlength = computed(() => spec.value.maxlength);
const canSendNow = computed(() => canSend(props.cap, symbol.value));

function onCardClick(): void {
  if (locked.value) {
    void router.push(connectPath(props.cap));
    return;
  }
  if (needsInline.value) {
    inlineOpen.value = !inlineOpen.value;
    return;
  }
  // 零参数 / Skill：派生问句直接发，参数已在进入对话前齐全
  emit("ask", deriveAsk(props.cap), props.cap.key);
}

function onAskInline(): void {
  if (!canSendNow.value) return;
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

.chat-cap--locked {
  border-style: dashed;
}

.chat-cap__locked {
  padding: 1px 6px;
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-tertiary-ink);
  background-color: var(--bg-soft);
  border-radius: var(--radius-sm);
}

.chat-cap__hint {
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

/* 提供商：极轻的次级小字，无底色，用户能看到即可，不与「新/需连接」徽章抢视觉 */
.chat-cap__provider {
  margin-left: var(--space-1);
  font-size: var(--text-label);
  font-weight: 400;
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
