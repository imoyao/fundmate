<!--
  空态：能力目录（功能型空态，不是营销落地页）。

  2026-12 #3743 改版：数据源从前端硬编码 AGENT_CAPABILITIES 换成后端单一真源
  GET /api/agent/capabilities/（由 useCapabilities 加载后作为 props 传入），
  新增能力注册即出现，不再手改前端。保留三段式：主入口大卡 / 常用 3 项 /
  更多能力按组折叠；卡片交互（点即问 / inline 填参）在 AgentCapabilityCard.vue。

  本文件只负责编排（分几段、怎么分、展开与否）；单卡结构与样式在 AgentCapabilityCard。
-->
<template>
  <div class="chat-hero" data-region="agent-capabilities">
    <div class="chat-hero__intro">
      <h2 class="chat-hero__title">想查什么，直接问</h2>
      <p class="chat-hero__desc">
        能查持仓、收益、交易流水和基金资料。只读账本，不改数据。不做涨跌预测，也不给买卖建议。
      </p>
    </div>

    <p v-if="!capabilities.length" class="chat-hero__empty">
      能力目录加载中或暂不可用，你可以直接在下方输入框提问。
    </p>

    <template v-else>
      <!-- 主入口：整行大卡，视觉权重最高（零参数的首个能力） -->
      <AgentCapabilityCard v-if="primary" :cap="primary" primary @ask="ask" />

      <!-- 常用 3 项：一屏可见、固定槽数（按最近使用排序） -->
      <div class="chat-hero__grid chat-hero__grid--pinned">
        <AgentCapabilityCard
          v-for="cap in pinned"
          :key="cap.key"
          :cap="cap"
          @ask="ask"
        />
      </div>

      <!-- 更多能力：默认折叠，按后端分组展开 -->
      <div v-if="restGroups.length > 0" class="chat-hero__more">
        <button
          type="button"
          class="chat-hero__toggle"
          :aria-expanded="moreOpen ? 'true' : 'false'"
          aria-controls="agent-capability-more"
          @click="moreOpen = !moreOpen"
        >
          <span>更多能力（{{ restCount }} 项）</span>
          <el-icon
            class="chat-hero__toggle-icon"
            :class="{ 'is-open': moreOpen }"
            aria-hidden="true"
          >
            <ArrowDown />
          </el-icon>
        </button>

        <div
          v-show="moreOpen"
          id="agent-capability-more"
          class="chat-hero__more-body"
        >
          <section
            v-for="g in restGroups"
            :key="g.group"
            class="chat-hero__group"
          >
            <h3 class="chat-hero__group-title">
              {{ groupLabels[g.group] || g.group }}
            </h3>
            <div class="chat-hero__grid">
              <AgentCapabilityCard
                v-for="cap in g.items"
                :key="cap.key"
                :cap="cap"
                @ask="ask"
              />
            </div>
          </section>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { ArrowDown } from "@element-plus/icons-vue";
import AgentCapabilityCard from "./AgentCapabilityCard.vue";
import type { AgentCapability } from "@/api/agent";
import { groupCapabilities } from "../capabilityModel";
import { useRecentCapabilities } from "../useRecentCapabilities";

defineOptions({ name: "AgentCapabilityGrid" });

const props = defineProps<{
  capabilities: readonly AgentCapability[];
  groupLabels: Record<string, string>;
}>();

const emit = defineEmits<{
  (e: "ask", question: string): void;
}>();

/** 卡片点选：记一次最近使用（主入口不记，避免和自己重复），再向上抛问句 */
function ask(question: string, key: string): void {
  if (key && key !== primary.value?.key) record(key);
  emit("ask", question);
}

/** 主入口： account 组首个零参数能力（通常是资产总览），没有就取首个零参数能力 */
const primary = computed<AgentCapability | null>(() => {
  const none = props.capabilities.filter(c => c.arg_mode === "none");
  return none.find(c => c.group === "account") ?? none[0] ?? null;
});

/** 默认常用 key：主入口之外的前 3 个零参数能力（稳定 key = 后端工具名/Skill 名） */
const defaultPinnedKeys = computed<string[]>(() =>
  props.capabilities
    .filter(c => c.arg_mode === "none" && c.key !== primary.value?.key)
    .slice(0, 3)
    .map(c => c.key)
);

const { pinned: pinnedKeys, record } = useRecentCapabilities(
  () => defaultPinnedKeys.value
);

const pinned = computed<AgentCapability[]>(() =>
  pinnedKeys.value
    .map(key => props.capabilities.find(c => c.key === key))
    .filter((c): c is AgentCapability => Boolean(c))
);

const rest = computed<AgentCapability[]>(() => {
  const used = new Set(pinned.value.map(c => c.key));
  return props.capabilities.filter(
    c => c.key !== primary.value?.key && !used.has(c.key)
  );
});

const restCount = computed(() => rest.value.length);
const restGroups = computed(() => groupCapabilities(rest.value));
const moreOpen = ref(false);
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.chat-hero {
  display: flex;
  flex-direction: column;
  gap: var(--space-compact);

  /* 上内边距上限从 32px 收到 16px：配合页头 48→24px 一起收紧空态顶部留白。 */
  padding: clamp(8px, 3vh, 16px) 0 var(--space-standard);
}

.chat-hero__intro {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.chat-hero__title {
  margin: 0;
  font-size: var(--text-heading);
  font-weight: 600;
  line-height: 1.45;
  color: var(--text-primary);
}

.chat-hero__desc,
.chat-hero__empty {
  margin: 0;
  font-size: var(--text-small);
  line-height: 1.6;
  color: var(--text-secondary);
}

.chat-hero__grid {
  display: grid;
  grid-template-columns: 1fr;
  gap: var(--space-2) var(--space-4);

  @include bp.above("sm") {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.chat-hero__grid--pinned {
  @include bp.above("lg") {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

.chat-hero__more {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  margin-top: var(--space-2);
}

.chat-hero__toggle {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  align-self: flex-start;
  padding: var(--space-1) var(--space-2);
  margin-left: calc(var(--space-2) * -1);
  font-family: inherit;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: none;
  border: none;
  border-radius: var(--radius-sm);
  transition:
    color 0.15s ease,
    background-color 0.15s ease;

  &:hover {
    color: var(--text-primary);
    background-color: var(--bg-soft);
  }

  &:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
}

.chat-hero__toggle-icon {
  transition: transform 0.15s ease;

  &.is-open {
    transform: rotate(180deg);
  }
}

.chat-hero__more-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.chat-hero__group-title {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-tertiary-ink);
}

@include bp.below("md") {
  .chat-hero__title {
    font-size: var(--text-body);
  }
}
</style>
