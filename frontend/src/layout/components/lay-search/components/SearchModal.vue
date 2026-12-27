<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import AddToWatchlistModal from "@/components/QuickEntry/AddToWatchlistModal.vue";
import SearchResult from "./SearchResult.vue";
import SearchFooter from "./SearchFooter.vue";
import SearchHistory from "./SearchHistory.vue";
import ProductSearchResult from "./ProductSearchResult.vue";
import { useHeaderSearch } from "../composables/useHeaderSearch";
import type { SearchTab } from "../types";
import SearchIcon from "~icons/ri/search-line";

interface Props {
  /** 弹窗显隐 */
  value: boolean;
}

const props = withDefaults(defineProps<Props>(), {});

const emit = defineEmits<{
  (e: "update:value", val: boolean): void;
}>();

const show = computed({
  get: () => props.value,
  set: val => emit("update:value", val)
});

const TAB_OPTIONS = [
  { label: "产品资源", value: "asset" },
  { label: "菜单", value: "menu" }
] as const;

const search = useHeaderSearch(show);

const bodyRef = ref<HTMLElement | null>(null);
const inputRef = ref<{ focus: () => void } | null>(null);

function focusInput() {
  nextTick(() => inputRef.value?.focus());
}

function handleTabChange(tab: string | number) {
  search.switchTab(tab as SearchTab);
  focusInput();
}

function scrollActiveIntoView() {
  nextTick(() => {
    bodyRef.value
      ?.querySelector(".is-active")
      ?.scrollIntoView({ block: "nearest" });
  });
}

watch(
  [
    search.productActiveKey,
    search.menuActivePath,
    search.historyActiveKey,
    search.keyword
  ],
  scrollActiveIntoView
);
</script>

<template>
  <el-dialog
    v-model="show"
    top="8vh"
    class="pure-search-dialog"
    :show-close="true"
    :width="'var(--dialog-width-wide)'"
    append-to-body
    destroy-on-close
    @opened="focusInput"
  >
    <template #header>
      <div class="pure-search-header">
        <SegmentedControl
          :model-value="search.activeTab.value"
          :options="TAB_OPTIONS"
          aria-label="搜索范围"
          @change="handleTabChange"
        />
      </div>
    </template>

    <el-input
      ref="inputRef"
      v-model="search.keyword.value"
      size="large"
      clearable
      :placeholder="
        search.activeTab.value === 'asset'
          ? '搜索股票、基金、ETF、可转债、指数、投顾组合、基金经理'
          : '搜索菜单（支持中文与拼音首字母）'
      "
      :aria-label="
        search.activeTab.value === 'asset' ? '搜索产品资源' : '搜索菜单'
      "
      class="pure-search-input"
      @input="search.handleSearch"
      @clear="search.handleSearch"
    >
      <template #prefix>
        <IconifyIconOffline
          :icon="SearchIcon"
          class="pure-search-prefix-icon"
        />
      </template>
      <template #suffix>
        <IconifyIconOffline
          v-if="
            search.productLoading.value && search.activeTab.value === 'asset'
          "
          icon="ep:loading"
          class="pure-search-loading-icon"
        />
      </template>
    </el-input>

    <div ref="bodyRef" class="pure-search-body">
      <SearchHistory
        v-if="search.showSearchHistory.value"
        v-model:value="search.historyActiveKey.value"
        :mode="search.activeTab.value"
        :asset-options="search.assetHistoryRows.value"
        :menu-options="search.menuHistory.value"
        :watched-map="search.assetHistoryWatchedMap.value"
        @select-asset="search.openAssetHistoryRow"
        @select-menu="search.openMenu"
        @delete-asset="search.deleteAssetHistory"
        @delete-menu="search.deleteMenuHistory"
        @clear="search.clearHistory"
        @add-watch="search.openAddWatch"
        @open-watchlist="search.openWatchlistPage"
      />
      <template v-else-if="search.showProductResult.value">
        <ProductSearchResult
          v-model:value="search.productActiveKey.value"
          :options="search.productRows.value"
          :watched-map="search.productWatchedMap.value"
          @select="search.openProductRow"
          @add-watch="search.openAddWatch"
          @open-watchlist="search.openWatchlistPage"
        />
        <div v-if="search.productHasMore.value" class="search-load-more">
          <button
            type="button"
            class="search-load-more-btn"
            :disabled="search.productLoadingMore.value"
            @click="search.loadMoreProducts"
          >
            {{ search.productLoadingMore.value ? "加载中…" : "加载更多结果" }}
          </button>
        </div>
      </template>
      <SearchResult
        v-else-if="search.showMenuResult.value"
        v-model:value="search.menuActivePath.value"
        :options="search.menuResultOptions.value"
        @select="search.openMenu"
      />
      <div v-else class="search-empty">
        <IconifyIconOffline
          v-if="
            !(search.productLoading.value && search.activeTab.value === 'asset')
          "
          :icon="SearchIcon"
          class="search-empty-icon"
        />
        <p class="search-empty-title">{{ search.emptyTitle.value }}</p>
        <p class="search-empty-hint">{{ search.emptyHint.value }}</p>
      </div>
    </div>

    <template #footer>
      <SearchFooter :total="search.total.value" />
    </template>
  </el-dialog>

  <AddToWatchlistModal
    v-model="search.addModalOpen.value"
    :initial-asset="search.pendingWatchAsset.value"
    @submitted="search.handleWatchSubmitted"
  />
</template>

<style lang="scss" scoped>
.pure-search-header {
  display: flex;
  align-items: center;
  padding-right: 32px;
}

.pure-search-prefix-icon {
  font-size: var(--text-body);
  color: var(--text-tertiary-ink);
}

.pure-search-loading-icon {
  font-size: var(--text-body);
  color: var(--brand-700);
  animation: pure-search-spin 1s linear infinite;
}

.pure-search-body {
  max-height: min(54vh, 480px);
  overflow-y: auto;
  scrollbar-gutter: stable;
}

.search-load-more {
  display: flex;
  justify-content: center;
  padding: var(--space-1) 0 var(--space-2);
}

.search-load-more-btn {
  padding: 4px 12px;
  font-size: var(--text-label);
  color: var(--brand-700);
  cursor: pointer;
  background: var(--brand-100);
  border: 0;
  border-radius: var(--radius-button);
}

.search-load-more-btn:disabled {
  cursor: wait;
  opacity: 0.7;
}

.search-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 160px;
  padding: var(--space-standard) var(--space-compact);
  text-align: center;
}

.search-empty-icon {
  margin-bottom: var(--space-2);
  font-size: var(--text-display);
  color: var(--text-tertiary);
}

.search-empty-title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.search-empty-hint {
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

@keyframes pure-search-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
