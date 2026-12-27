<template>
  <div class="asset-row-main">
    <span class="asset-row-name" :title="row.name">{{ row.name }}</span>
    <span v-if="row.sub" class="asset-row-sub" :title="row.sub">{{
      row.sub
    }}</span>
    <span class="asset-row-type" :class="typeClass">{{ row.type }}</span>
    <button
      v-if="watched"
      type="button"
      class="asset-row-watch asset-row-watch--on"
      title="已加入自选，点击前往自选页管理"
      aria-label="已自选，前往自选页管理"
      @click.stop="emit('openWatchlist')"
      @keydown.enter.stop
    >
      <IconifyIconOffline icon="ep:star-filled" class="asset-row-watch-icon" />
      <span>已自选</span>
    </button>
    <button
      v-else
      type="button"
      class="asset-row-watch asset-row-watch--off"
      title="加入自选（可选分组 / 标签）"
      aria-label="加入自选"
      @click.stop="emit('addWatch')"
      @keydown.enter.stop
    >
      <IconifyIconOffline icon="ep:star" class="asset-row-watch-icon" />
      <span>加自选</span>
    </button>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { ProductSearchRow } from "../productSearchModel";

const props = withDefaults(
  defineProps<{
    row: ProductSearchRow;
    /** 是否已在用户自选列表中 */
    watched?: boolean;
  }>(),
  { watched: false }
);

const emit = defineEmits<{
  (e: "addWatch"): void;
  (e: "openWatchlist"): void;
}>();

/** 类型胶囊配色类：色值统一取 colors.css 的 --asset-cat-* 令牌，未知品类回退中性灰 */
const KNOWN_CAT_KEYS = new Set([
  "stock",
  "fund",
  "etf",
  "index",
  "bond",
  "portfolio",
  "manager"
]);

const typeClass = computed(() =>
  KNOWN_CAT_KEYS.has(props.row.typeKey)
    ? `asset-row-type--${props.row.typeKey}`
    : "asset-row-type--default"
);
</script>

<style lang="scss" scoped>
.asset-row-main {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  width: 100%;
  min-width: 0;
}

.asset-row-name {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-small);
  font-weight: 600;
  line-height: 20px;
  color: var(--text-primary);
  white-space: nowrap;
}

.asset-row-sub {
  flex: 0 1 auto;
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  line-height: 20px;
  color: var(--text-tertiary-ink);
  white-space: nowrap;
}

.asset-row-type {
  flex-shrink: 0;
  padding: 1px 8px;
  font-size: var(--text-label);
  line-height: 18px;
  white-space: nowrap;
  border-radius: var(--radius-pill);
}

.asset-row-type--default {
  color: var(--text-secondary);
  background-color: var(--bg-soft);
}

.asset-row-type--stock {
  color: var(--asset-cat-stock);
  background-color: var(--asset-cat-stock-bg);
}

.asset-row-type--fund {
  color: var(--asset-cat-fund);
  background-color: var(--asset-cat-fund-bg);
}

.asset-row-type--etf {
  color: var(--asset-cat-etf);
  background-color: var(--asset-cat-etf-bg);
}

.asset-row-type--index {
  color: var(--asset-cat-index);
  background-color: var(--asset-cat-index-bg);
}

.asset-row-type--bond {
  color: var(--asset-cat-bond);
  background-color: var(--asset-cat-bond-bg);
}

.asset-row-type--portfolio {
  color: var(--asset-cat-portfolio);
  background-color: var(--asset-cat-portfolio-bg);
}

.asset-row-type--manager {
  color: var(--asset-cat-manager);
  background-color: var(--asset-cat-manager-bg);
}

.asset-row-watch {
  display: inline-flex;
  flex-shrink: 0;
  gap: 2px;
  align-items: center;
  justify-content: center;
  height: 24px;
  padding: 0 8px;
  font-size: var(--text-label);
  line-height: 1;
  cursor: pointer;
  border: 0;
  border-radius: var(--radius-pill);
  transition:
    background-color 150ms ease,
    color 150ms ease;
}

.asset-row-watch-icon {
  font-size: var(--text-small);
}

.asset-row-watch--off {
  color: var(--text-tertiary-ink);
  background: transparent;
}

.asset-row-watch--off:hover {
  color: var(--brand-700);
  background: var(--brand-100);
}

.asset-row-watch--on {
  color: var(--brand-700);
  background: var(--brand-100);
}

.asset-row-watch--on:hover {
  background: var(--bg-hover);
}

.asset-row-watch:focus-visible {
  outline: 1px solid var(--brand-400);
  outline-offset: 2px;
}
</style>
