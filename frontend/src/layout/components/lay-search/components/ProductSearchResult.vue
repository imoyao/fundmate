<script setup lang="ts">
import EnterOutlined from "@/assets/svg/enter_outlined.svg?component";
import AssetRowMain from "./AssetRowMain.vue";
import type { ProductSearchRow } from "../productSearchModel";

const props = withDefaults(
  defineProps<{
    options: ProductSearchRow[];
    /** 当前高亮行 key（键盘 ↑↓ / 鼠标悬停 / Tab 焦点同步维护） */
    value: string;
    /** 行 key → 是否已在自选 */
    watchedMap?: Record<string, boolean>;
  }>(),
  { watchedMap: () => ({}) }
);

const emit = defineEmits<{
  (e: "update:value", val: string): void;
  /** 点击 / 回车选中某行：直接携带该行对象，不再经 activeKey 间接查找 */
  (e: "select", row: ProductSearchRow): void;
  (e: "addWatch", row: ProductSearchRow): void;
  (e: "openWatchlist"): void;
}>();

function handleMouse(item: ProductSearchRow) {
  emit("update:value", item.key);
}

function handleTo(item: ProductSearchRow) {
  emit("update:value", item.key);
  emit("select", item);
}
</script>

<template>
  <div class="product-result" role="listbox" aria-label="产品搜索结果">
    <div
      v-for="item in options"
      :key="item.key"
      class="product-result-item"
      :class="{ 'is-active': item.key === props.value }"
      role="button"
      tabindex="0"
      @keydown.enter.stop.prevent="handleTo(item)"
      @click="handleTo(item)"
      @mouseenter="handleMouse(item)"
      @focus="handleMouse(item)"
    >
      <AssetRowMain
        :row="item"
        :watched="Boolean(props.watchedMap[item.key])"
        @add-watch="emit('addWatch', item)"
        @open-watchlist="emit('openWatchlist')"
      />
      <EnterOutlined
        v-if="item.key === props.value"
        class="product-result-enter"
      />
    </div>
  </div>
</template>

<style lang="scss" scoped>
.product-result {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: var(--space-1) 0 var(--space-2);
}

.product-result-item {
  display: flex;
  flex: none;
  gap: var(--space-2);
  align-items: center;
  min-height: 48px;
  padding: var(--space-2) var(--space-3);
  cursor: pointer;
  border-radius: var(--radius-sm);
  transition: background-color 150ms ease;

  &:hover {
    background-color: var(--bg-hover);
  }

  /* 选中态用软按钮语言（--brand-100 底），字号恒定 14px 不跳动；
     不再用实心主题色底 + 白字（低对比度且偏离设计语言）。 */
  &.is-active {
    background-color: var(--brand-100);

    :deep(.asset-row-name) {
      color: var(--brand-700);
    }
  }

  &:focus-visible {
    outline: 1px solid var(--brand-400);
    outline-offset: -1px;
  }
}

.product-result-enter {
  flex-shrink: 0;
  color: var(--brand-700);
}
</style>
