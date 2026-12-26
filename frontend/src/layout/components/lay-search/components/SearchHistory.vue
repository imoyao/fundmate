<template>
  <div class="history">
    <div class="history-header">
      <span class="history-title">搜索历史</span>
      <button type="button" class="history-clear" @click="emit('clear')">
        清空
      </button>
    </div>

    <template v-if="mode === 'asset'">
      <div
        v-for="item in assetOptions"
        :key="item.key"
        class="history-item"
        :class="{ 'is-active': item.key === active }"
        role="button"
        tabindex="0"
        @keydown.enter.stop.prevent="emit('selectAsset', item)"
        @click="handleSelectAsset(item)"
        @mouseenter="active = item.key"
        @focus="active = item.key"
      >
        <AssetRowMain
          :row="item"
          :watched="Boolean(props.watchedMap[item.key])"
          @add-watch="emit('addWatch', item)"
          @open-watchlist="emit('openWatchlist')"
        />
        <button
          type="button"
          class="history-delete"
          title="删除该条历史"
          aria-label="删除该条搜索历史"
          @click.stop="emit('deleteAsset', item.key)"
          @keydown.enter.stop
        >
          <IconifyIconOffline icon="ep:close" />
        </button>
      </div>
    </template>

    <template v-else>
      <div
        v-for="item in menuOptions"
        :key="item.path"
        class="history-item"
        :class="{ 'is-active': item.path === active }"
        role="button"
        tabindex="0"
        @keydown.enter.stop.prevent="emit('selectMenu', item)"
        @click="handleSelectMenu(item)"
        @mouseenter="active = item.path"
        @focus="active = item.path"
      >
        <component :is="useRenderIcon(item.meta?.icon)" class="history-icon" />
        <span class="history-item-title">{{ item.meta?.title }}</span>
        <button
          type="button"
          class="history-delete"
          title="删除该条历史"
          aria-label="删除该条搜索历史"
          @click.stop="emit('deleteMenu', item.path)"
          @keydown.enter.stop
        >
          <IconifyIconOffline icon="ep:close" />
        </button>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { useRenderIcon } from "@/components/ReIcon/src/hooks";
import AssetRowMain from "./AssetRowMain.vue";
import type { ProductSearchRow } from "../productSearchModel";
import type { optionsItem, SearchResultOption, SearchTab } from "../types";

const props = withDefaults(
  defineProps<{
    mode: SearchTab;
    value: string;
    /** 资产历史展示行（row.key 即详情页路径 path） */
    assetOptions?: ProductSearchRow[];
    /** 菜单历史条目 */
    menuOptions?: optionsItem[];
    watchedMap?: Record<string, boolean>;
  }>(),
  {
    assetOptions: () => [],
    menuOptions: () => [],
    watchedMap: () => ({})
  }
);

const emit = defineEmits<{
  (e: "update:value", val: string): void;
  (e: "selectAsset", row: ProductSearchRow): void;
  (e: "selectMenu", item: SearchResultOption): void;
  (e: "deleteAsset", path: string): void;
  (e: "deleteMenu", path: string): void;
  (e: "clear"): void;
  (e: "addWatch", row: ProductSearchRow): void;
  (e: "openWatchlist"): void;
}>();

const active = computed({
  get: () => props.value,
  set: val => emit("update:value", val)
});

function handleSelectAsset(item: ProductSearchRow) {
  active.value = item.key;
  emit("selectAsset", item);
}

function handleSelectMenu(item: optionsItem) {
  active.value = item.path;
  emit("selectMenu", item);
}
</script>

<style lang="scss" scoped>
.history {
  padding: var(--space-1) 0 var(--space-2);
}

.history-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-1) var(--space-3) var(--space-2);
}

.history-title {
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-secondary);
}

.history-clear {
  padding: 0 4px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  cursor: pointer;
  background: none;
  border: 0;
  border-radius: var(--radius-xs);

  &:hover {
    color: var(--brand-700);
  }
}

.history-item {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  min-height: 48px;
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
    background-color: var(--brand-100);

    .history-item-title {
      font-weight: 600;
      color: var(--brand-700);
    }
  }

  &:focus-visible {
    outline: 1px solid var(--brand-400);
    outline-offset: -1px;
  }
}

.history-icon {
  flex-shrink: 0;
  color: var(--text-tertiary-ink);
}

.history-item-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.history-delete {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  padding: 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
  cursor: pointer;
  background: transparent;
  border: 0;
  border-radius: var(--radius-xs);

  &:hover {
    color: var(--color-danger-ink);
    background-color: var(--bg-card);
  }
}
</style>
