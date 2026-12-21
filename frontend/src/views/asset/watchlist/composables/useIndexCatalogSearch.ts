// frontend/src/views/asset/watchlist/composables/useIndexCatalogSearch.ts
/**
 * 指数条配置弹窗的「名录搜索」（#3854）。
 *
 * 抽成 composable 而不是写在弹窗里：`IndexPersonalizationDialog.vue` 已贴着
 * 400 行（`scripts/check_vue_size.mjs` 只减不增），搜索这段是纯逻辑、与模板无关，
 * 放这里是零损失的减法。
 *
 * 语义：搜到即并入候选池（`registerRemoteEntries`），返回的是**目录 key**，
 * 由调用方按 key 从 `indexCatalogByKey` 取条目——这样搜索结果与内置 chip 走同一条
 * 渲染/点选路径，不需要第二套模板。
 */
import { computed, ref, type Ref } from "vue";
import { fetchIndexCatalog } from "@/api/products/indices";
import {
  indexCatalogByKey,
  keyForItem,
  registerRemoteEntries
} from "@/views/asset/watchlist/composables/indexCatalogRemote";
import type { IndexCatalogEntry } from "@/views/asset/watchlist/composables/indexCatalog";

/** 搜索防抖（与全局搜索 300ms 一致） */
const DEBOUNCE_MS = 300;

export function useIndexCatalogSearch(draftKeys: Ref<string[]>) {
  const query = ref("");
  const searching = ref(false);
  const hitKeys = ref<string[]>([]);
  let timer: ReturnType<typeof setTimeout> | null = null;

  function onInput(value: string): void {
    query.value = value;
    if (timer) clearTimeout(timer);
    const q = value.trim();
    if (!q) {
      hitKeys.value = [];
      return;
    }
    timer = setTimeout(async () => {
      searching.value = true;
      try {
        const res = await fetchIndexCatalog({ q, page_size: 30 });
        const items = res?.data?.items ?? [];
        registerRemoteEntries(items);
        hitKeys.value = items.map(keyForItem);
      } catch {
        // 名录搜不到不影响内置池：空结果即可，配置页不是关键路径，不弹错
        hitKeys.value = [];
      } finally {
        searching.value = false;
      }
    }, DEBOUNCE_MS);
  }

  /** 已加入草稿的条目从搜索结果里剔除（否则会显示成一条不能点的 chip） */
  const entries = computed<IndexCatalogEntry[]>(() =>
    hitKeys.value
      .filter(k => !draftKeys.value.includes(k))
      .map(k => indexCatalogByKey.value[k])
      .filter((e): e is IndexCatalogEntry => Boolean(e))
  );

  return { query, searching, entries, onInput };
}
