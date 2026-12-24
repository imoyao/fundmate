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

      <p v-if="!shown.length" class="cap-drawer__empty">
        没有匹配的能力，试试换一个词，或直接在下方输入框提问。
      </p>

      <template v-else>
        <!-- 最近使用：置顶区，独立于分组；搜索时不渲染（避免与命中项重复） -->
        <section v-if="recentCaps.length" class="cap-drawer__group">
          <h3 class="cap-drawer__group-title">最近使用</h3>
          <div class="cap-drawer__cards">
            <AgentCapabilityCard
              v-for="cap in recentCaps"
              :key="cap.key"
              :cap="cap"
              @ask="onAsk"
            />
          </div>
        </section>

        <!-- 分组：搜索时强制展开；无搜索时按用户点开的组 -->
        <section v-for="g in groups" :key="g.group" class="cap-drawer__group">
          <button
            type="button"
            class="cap-drawer__group-title cap-drawer__group-toggle"
            :aria-expanded="isOpen(g.group) ? 'true' : 'false'"
            :aria-controls="`cap-drawer-group-${g.group}`"
            @click="toggleGroup(g.group)"
          >
            <span>
              {{ groupLabels[g.group] || g.group }}
              <span class="cap-drawer__group-count">
                {{ g.items.length }}
              </span>
            </span>
            <el-icon
              class="cap-drawer__group-chevron"
              :class="{ 'is-open': isOpen(g.group) }"
              aria-hidden="true"
            >
              <ArrowDown />
            </el-icon>
          </button>
          <div
            v-if="isOpen(g.group)"
            :id="`cap-drawer-group-${g.group}`"
            class="cap-drawer__cards"
          >
            <AgentCapabilityCard
              v-for="cap in g.items"
              :key="cap.key"
              :cap="cap"
              @ask="onAsk"
            />
          </div>
        </section>
      </template>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { ArrowDown } from "@element-plus/icons-vue";
import AgentCapabilityCard from "./AgentCapabilityCard.vue";
import type { AgentCapability } from "@/api/agent";
import { groupCapabilities, relevance } from "../capabilityModel";
import { useRecentCapabilities } from "../useRecentCapabilities";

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

/** 展开态：默认只有第一组展开（见 isOpen），其余折叠 */
const expandedGroups = ref<Set<string>>(new Set());
const searched = computed(() => keyword.value.trim().length > 0);

const shown = computed<AgentCapability[]>(() => {
  const kw = keyword.value.trim();
  if (!kw) return [...props.capabilities];
  return props.capabilities
    .map((cap, index) => ({ cap, index, score: relevance(cap, kw) }))
    .filter(x => x.score > 0)
    .sort((a, b) => b.score - a.score || a.index - b.index)
    .map(x => x.cap);
});

/**
 * 最近使用（置顶区）：复用 Hero 的同一份本地记忆，键与写入都在 useRecentCapabilities。
 * 只在无搜索词时出现——搜索态下它会把「命中项」再列一遍，读起来像重复结果。
 */
const { recent, record } = useRecentCapabilities();
const recentCaps = computed<AgentCapability[]>(() => {
  if (searched.value) return [];
  const byKey = new Map(props.capabilities.map(c => [c.key, c]));
  return recent.value
    .map(k => byKey.get(k))
    .filter((c): c is AgentCapability => Boolean(c));
});

const groups = computed(() => groupCapabilities(shown.value));

/** 搜索时全展开；否则用户点开的组展开，未点过时只展开第一组 */
function isOpen(group: string): boolean {
  if (searched.value) return true;
  if (expandedGroups.value.has(group)) return true;
  return group === groups.value[0]?.group;
}

function toggleGroup(group: string): void {
  if (searched.value) return; // 搜索态强制全展开，点它没有意义
  if (expandedGroups.value.has(group)) {
    expandedGroups.value.delete(group);
  } else {
    expandedGroups.value.add(group);
  }
}

function onAsk(question: string, key: string): void {
  record(key);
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
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  width: 100%;
  margin: 0;
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-tertiary-ink);
}

.cap-drawer__group-toggle {
  padding: var(--space-1) 0;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  background: none;
  border: none;
  border-radius: var(--radius-sm);

  &:hover,
  &:focus-visible {
    color: var(--text-primary);
  }

  &:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
}

.cap-drawer__group-count {
  margin-left: var(--space-1);
  font-weight: 400;
  color: var(--text-tertiary);
}

.cap-drawer__group-chevron {
  transition: transform 0.15s ease;

  &.is-open {
    transform: rotate(180deg);
  }
}

.cap-drawer__cards {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
</style>
