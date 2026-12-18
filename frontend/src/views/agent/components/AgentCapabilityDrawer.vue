<!--
  常驻能力抽屉（#3743）：从输入框旁的「能力」按钮打开，浏览全部能力、点选即问。

  与空态 Hero 共用同一份后端真源（capabilities props）与同一张 AgentCapabilityCard，
  不在两处维护能力清单或卡片 UI。搜索框按触发词 / 标签 / 说明过滤（复用 relevance）。
-->
<template>
  <el-drawer
    :model-value="open"
    title="能力目录"
    size="min(420px, 92vw)"
    direction="rtl"
    @update:model-value="$emit('update:open', $event)"
  >
    <div class="cap-drawer">
      <el-input
        v-model="keyword"
        class="cap-drawer__search"
        placeholder="搜索能力，如「风格」「任期」「好生意」"
        clearable
      />
      <p class="cap-drawer__count">共 {{ shown.length }} 项能力</p>

      <div v-for="g in groups" :key="g.group" class="cap-drawer__group">
        <h3 class="cap-drawer__group-title">
          {{ groupLabels[g.group] || g.group }}
        </h3>
        <div class="cap-drawer__cards">
          <AgentCapabilityCard
            v-for="cap in g.items"
            :key="cap.key"
            :cap="cap"
            @ask="onAsk"
          />
        </div>
      </div>

      <p v-if="!shown.length" class="cap-drawer__empty">
        没有匹配的能力，试试更短的关键词。
      </p>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import AgentCapabilityCard from "./AgentCapabilityCard.vue";
import type { AgentCapability } from "@/api/agent";
import { groupCapabilities, relevance } from "../capabilityModel";

defineOptions({ name: "AgentCapabilityDrawer" });

const props = defineProps<{
  open: boolean;
  capabilities: readonly AgentCapability[];
  groupLabels: Record<string, string>;
}>();

const emit = defineEmits<{
  (e: "update:open", value: boolean): void;
  (e: "ask", question: string): void;
}>();

const keyword = ref("");

const shown = computed<AgentCapability[]>(() => {
  const kw = keyword.value.trim();
  if (!kw) return [...props.capabilities];
  return props.capabilities
    .map((cap, index) => ({ cap, index, score: relevance(cap, kw) }))
    .filter(x => x.score > 0)
    .sort((a, b) => b.score - a.score || a.index - b.index)
    .map(x => x.cap);
});

const groups = computed(() => groupCapabilities(shown.value));

function onAsk(question: string): void {
  emit("update:open", false);
  emit("ask", question);
}
</script>

<style lang="scss" scoped>
.cap-drawer {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.cap-drawer__search {
  margin-bottom: var(--space-1);
}

.cap-drawer__count,
.cap-drawer__empty {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.cap-drawer__group {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.cap-drawer__group-title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-tertiary-ink);
}

.cap-drawer__cards {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
</style>
