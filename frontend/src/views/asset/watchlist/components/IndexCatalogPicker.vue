<script setup lang="ts">
// 指数条配置弹窗的「可选指数」选择器（#3854 从 IndexPersonalizationDialog 拆出）。
//
// 拆因：弹窗已贴着 400 行（`scripts/check_vue_size.mjs` 只减不增），而「搜索 + 分组 chips」
// 是一块自洽的选择器——列表来自目录（内置 ∪ 远端），点击只向上抛 key，不碰草稿与持久化。
import { computed } from "vue";
import {
  indexGroupLabel,
  type IndexMarketGroup
} from "@/views/asset/watchlist/composables/indexCatalog";
import { indexCatalogAll } from "@/views/asset/watchlist/composables/indexCatalogRemote";
import { useIndexCatalogSearch } from "@/views/asset/watchlist/composables/useIndexCatalogSearch";
const props = defineProps<{
  /** 已加入草稿的 key（从这里剔除，避免出现「点了没反应」的 chip） */
  draft: string[];
  /** 是否已达上限（禁用全部 chip） */
  full: boolean;
}>();
const emit = defineEmits<{ add: [key: string] }>();

const GROUP_ORDER: IndexMarketGroup[] = ["CN", "HK", "US", "GLOBAL"];

const draftRef = computed(() => props.draft);
const available = computed(() =>
  indexCatalogAll.value.filter(e => !props.draft.includes(e.key))
);
function availableByGroup(g: IndexMarketGroup) {
  return available.value.filter(e => e.group === g);
}

const {
  query: searchQuery,
  searching,
  entries: searchEntries,
  onInput: onSearchInput
} = useIndexCatalogSearch(draftRef);
</script>

<template>
  <div>
    <el-input
      v-model="searchQuery"
      class="opt-search"
      size="small"
      clearable
      :placeholder="
        searching
          ? '搜索中…'
          : '搜索更多指数：名称或代码，如「中证红利」「931151」'
      "
      @input="onSearchInput"
    />
    <div v-if="searchEntries.length" class="opt-group">
      <div class="opt-group__label">搜索结果</div>
      <div class="opt-chips">
        <button
          v-for="e in searchEntries"
          :key="e.key"
          type="button"
          class="opt-chip"
          :disabled="full"
          :title="e.detailSymbol"
          @click="emit('add', e.key)"
        >
          + {{ e.name }}<span class="opt-chip__code">{{ e.detailSymbol }}</span>
        </button>
      </div>
    </div>
    <div v-for="g in GROUP_ORDER" :key="g" class="opt-group">
      <div class="opt-group__label">{{ indexGroupLabel(g) }}</div>
      <div class="opt-chips">
        <button
          v-for="e in availableByGroup(g)"
          :key="e.key"
          type="button"
          class="opt-chip"
          :disabled="full"
          :title="full ? '已达上限，请先删除一个' : ''"
          @click="emit('add', e.key)"
        >
          + {{ e.name }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
/* 名录搜索框（#3854）：与下方 chip 列表同区，间距比 opt-group 略小 */
.opt-search {
  margin-bottom: 10px;
}

.opt-group {
  margin-bottom: 10px;

  &__label {
    margin-bottom: 6px;
    font-size: var(--text-label);
    color: var(--text-secondary);
  }
}

.opt-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.opt-chip {
  padding: 4px 12px;
  font: inherit;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-card, #fff);
  border: 1px solid var(--border-light, #f0ebe4);
  border-radius: var(--radius-pill, 9999px);
  transition:
    background-color 150ms ease,
    border-color 150ms ease,
    color 150ms ease;

  &:hover:not(:disabled) {
    color: var(--text-primary);
    border-color: var(--border-strong, #d9d2c7);
  }

  &:disabled {
    cursor: not-allowed;
    opacity: 0.5;
  }
}

/* 搜索结果的代码角标：名称已能区分时仍给一眼代码，避免同名不同码选错 */
.opt-chip__code {
  margin-left: 6px;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}
</style>
