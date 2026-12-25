<script setup lang="ts">
import { computed, ref } from "vue";
import { useNav } from "@/layout/hooks/useNav";
import SearchResult from "./SearchResult.vue";
import SearchFooter from "./SearchFooter.vue";
import SearchHistory from "./SearchHistory.vue";
import ProductSearchResult from "./ProductSearchResult.vue";
import { useHeaderSearch } from "../composables/useHeaderSearch";
import type { optionsItem, dragItem } from "../types";
import SearchIcon from "~icons/ri/search-line";

interface Props {
  /** 弹窗显隐 */
  value: boolean;
}

interface Emits {
  (e: "update:value", val: boolean): void;
}

const emit = defineEmits<Emits>();
const props = withDefaults(defineProps<Props>(), {});
const { device } = useNav();

const show = computed({
  get: () => props.value,
  set: (val: boolean) => emit("update:value", val)
});
const productResultRef = ref();
const resultRef = ref();
const historyRef = ref();
const scrollbarRef = ref();
const inputRef = ref<HTMLInputElement | null>(null);

const search = useHeaderSearch(show);

function scrollTo(index: number) {
  const target = search.showProductResult.value
    ? productResultRef.value
    : search.showMenuResult.value
      ? resultRef.value
      : historyRef.value;
  const scrollTop = target?.handleScroll(index) ?? 0;
  scrollbarRef.value?.setScrollTop(scrollTop);
}

function handleProductClick(row: (typeof search.productRows.value)[number]) {
  const index = search.productRows.value.findIndex(
    item => item.key === row.key
  );
  search.handleProductClick(row);
  if (index >= 0) scrollTo(index);
}

function handleProductEnter() {
  const row = search.productRows.value.find(
    item => item.key === search.productActiveKey.value
  );
  if (row) handleProductClick(row);
}

function handleEnter() {
  search.handleEnter();
}

function handleDelete(item: optionsItem) {
  search.handleDelete(item);
}

function handleCollect(item: optionsItem) {
  search.handleCollect(item);
}

function handleDrag(item: dragItem) {
  search.handleDrag(item);
}

function handleClose() {
  search.handleClose();
}

function handleTabChange(tab: string | number) {
  search.switchTab(tab);
  inputRef.value?.focus();
}
</script>

<template>
  <el-dialog
    v-model="show"
    top="5vh"
    class="pure-search-dialog"
    :show-close="false"
    :width="device === 'mobile' ? '80vw' : '40vw'"
    :before-close="handleClose"
    :style="{ borderRadius: '6px' }"
    append-to-body
    @opened="inputRef.focus()"
    @closed="inputRef.blur()"
  >
    <el-tabs
      :model-value="search.activeTab.value"
      @tab-change="handleTabChange"
    >
      <el-tab-pane label="产品资源" name="asset" />
      <el-tab-pane label="菜单" name="menu" />
    </el-tabs>
    <el-input
      ref="inputRef"
      v-model="search.keyword.value"
      size="large"
      clearable
      :placeholder="
        search.activeTab.value === 'asset'
          ? '搜索基金、股票、可转债、基金经理（名称或代码）'
          : '搜索菜单（支持拼音搜索）'
      "
      :aria-label="
        search.activeTab.value === 'asset' ? '搜索产品资源' : '搜索菜单'
      "
      @input="search.handleSearch"
    >
      <template #prefix>
        <IconifyIconOffline
          :icon="SearchIcon"
          class="text-primary w-[24px] h-[24px]"
        />
      </template>
    </el-input>
    <div class="search-content">
      <el-scrollbar ref="scrollbarRef" max-height="calc(90vh - 180px)">
        <el-empty
          v-if="search.showEmpty.value"
          :description="search.emptyText.value"
        />
        <SearchHistory
          v-if="search.showSearchHistory.value"
          ref="historyRef"
          v-model:value="search.historyPath.value"
          :options="search.historyOptions.value"
          @click="handleEnter"
          @delete="handleDelete"
          @collect="handleCollect"
          @drag="handleDrag"
        />
        <ProductSearchResult
          v-if="search.showProductResult.value"
          ref="productResultRef"
          v-model:value="search.productActiveKey.value"
          :options="search.productRows.value"
          :navigable="
            Boolean(search.productPaths.value[search.productActiveKey.value])
          "
          @enter="handleProductEnter"
        />
        <SearchResult
          v-if="search.showMenuResult.value"
          ref="resultRef"
          v-model:value="search.menuActivePath.value"
          :options="search.menuResultOptions.value"
          @click="handleEnter"
        />
      </el-scrollbar>
    </div>
    <template #footer>
      <SearchFooter :total="search.total.value" />
    </template>
  </el-dialog>
</template>

<style lang="scss" scoped>
.search-content {
  margin-top: 12px;
}
</style>
