<script setup lang="ts">
import { computed } from "vue";
import type { ResultProps as Props, SearchResultOption } from "../types";
import { useRenderIcon } from "@/components/ReIcon/src/hooks";
import EnterOutlined from "@/assets/svg/enter_outlined.svg?component";

const props = withDefaults(defineProps<Props>(), {});

const emit = defineEmits<{
  (e: "update:value", val: string): void;
  (e: "select", item: SearchResultOption): void;
}>();

const active = computed({
  get() {
    return props.value;
  },
  set(val: string) {
    emit("update:value", val);
  }
});

function handleMouse(item: SearchResultOption) {
  active.value = item.path;
}

function handleTo(item: SearchResultOption) {
  emit("update:value", item.path);
  emit("select", item);
}
</script>

<template>
  <div class="result" aria-label="菜单搜索结果">
    <!--
      @focus 与 @mouseenter 走同一个函数：搜索面板是复合控件，
      Tab 聚焦到第 N 条时 active 同步到第 N 条，按 Enter 打开的即该条（#1842）。
    -->
    <div
      v-for="item in options"
      :key="item.path"
      class="result-item"
      :class="{ 'is-active': item.path === active }"
      role="button"
      tabindex="0"
      @keydown.enter.stop.prevent="handleTo(item)"
      @click="handleTo(item)"
      @mouseenter="handleMouse(item)"
      @focus="handleMouse(item)"
    >
      <component :is="useRenderIcon(item.meta?.icon)" class="result-icon" />
      <span class="result-item-title">{{ item.meta?.title }}</span>
      <EnterOutlined v-if="item.path === active" class="result-enter-icon" />
    </div>
  </div>
</template>

<style lang="scss" scoped>
.result {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: var(--space-1) 0 var(--space-2);
}

.result-item {
  display: flex;
  flex: none;
  gap: var(--space-2);
  align-items: center;
  min-height: 44px;
  padding: var(--space-2) var(--space-3);
  font-size: var(--text-small);
  color: var(--text-primary);
  cursor: pointer;
  border-radius: var(--radius-sm);
  transition: background-color 150ms ease;

  &:hover {
    background-color: var(--bg-hover);
  }

  &.is-active {
    font-size: var(--text-small);
    color: var(--text-primary);
    background-color: var(--brand-100);

    .result-item-title {
      font-weight: 600;
      color: var(--brand-700);
    }
  }

  &:focus-visible {
    outline: 1px solid var(--brand-400);
    outline-offset: -1px;
  }
}

.result-icon {
  flex-shrink: 0;
  color: var(--text-tertiary-ink);
}

.result-item-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.result-enter-icon {
  flex-shrink: 0;
  color: var(--brand-700);
}
</style>
