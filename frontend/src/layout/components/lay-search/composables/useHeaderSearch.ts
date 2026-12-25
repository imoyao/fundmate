// frontend/src/layout/components/lay-search/composables/useHeaderSearch.ts
/**
 * 顶部全局搜索状态与交互（#4059）。
 *
 * 默认 tab 是「产品资源」，输入走既有聚合检索 `/api/search/assets/`，
 * 展示列复用 `assetOptionColumns.rowColumns`（组合类不露内部码）；
 * 「菜单」降级为次级 tab，保留原有 pinyin-pro 拼音搜索与快捷键交互。
 *
 * 历史/收藏按 tab 隔离：产品走 `asset-search-history` / `asset-search-collect`，
 * 菜单仍走 `menu-search-history` / `menu-search-collect`，两者互不污染。
 */
import { match } from "pinyin-pro";
import { computed, ref, shallowRef, watch, type Ref } from "vue";
import { useRouter } from "vue-router";
import { useDebounceFn, onKeyStroke } from "@vueuse/core";
import { cloneDeep, isAllEmpty, storageLocal } from "@pureadmin/utils";
import { getConfig } from "@/config";
import { searchAssets } from "@/api/search";
import { usePermissionStoreHook } from "@/store/modules/permission";
import {
  buildProductSearchModel,
  productHistoryItem,
  type ProductSearchRow
} from "../productSearchModel";
import type { optionsItem, dragItem } from "../types";

export type SearchTab = "asset" | "menu";

interface MenuNode {
  path: string;
  meta?: { title?: string; icon?: string };
  children?: MenuNode[];
}

const HISTORY_TYPE = "history";
const COLLECT_TYPE = "collect";
const MENU_HISTORY_KEY = "menu-search-history";
const MENU_COLLECT_KEY = "menu-search-collect";
const ASSET_HISTORY_KEY = "asset-search-history";
const ASSET_COLLECT_KEY = "asset-search-collect";

export function useHeaderSearch(visible: Ref<boolean>) {
  const router = useRouter();
  const activeTab = ref<SearchTab>("asset");
  const keyword = ref("");
  const productRows = shallowRef<ProductSearchRow[]>([]);
  const productPaths = ref<Record<string, string>>({});
  const productActiveKey = ref("");
  const productLoading = ref(false);
  const productError = ref(false);
  const menuResultOptions = shallowRef<MenuNode[]>([]);
  const menuActivePath = ref("");
  const historyOptions = shallowRef<optionsItem[]>([]);
  const historyPath = ref("");
  const historyNum = getConfig().MenuSearchHistory;

  const menusData = computed<MenuNode[]>(
    () =>
      cloneDeep(usePermissionStoreHook().wholeMenus) as unknown as MenuNode[]
  );

  const storageKeys = computed(() =>
    activeTab.value === "asset"
      ? { history: ASSET_HISTORY_KEY, collect: ASSET_COLLECT_KEY }
      : { history: MENU_HISTORY_KEY, collect: MENU_COLLECT_KEY }
  );

  const showProductResult = computed(
    () =>
      activeTab.value === "asset" &&
      Boolean(keyword.value.trim()) &&
      productRows.value.length > 0
  );
  const showMenuResult = computed(
    () =>
      activeTab.value === "menu" &&
      Boolean(keyword.value) &&
      menuResultOptions.value.length > 0
  );
  const showSearchHistory = computed(
    () => !keyword.value.trim() && historyOptions.value.length > 0
  );
  const showEmpty = computed(() => {
    if (
      showProductResult.value ||
      showMenuResult.value ||
      showSearchHistory.value
    )
      return false;
    if (
      activeTab.value === "asset" &&
      (productLoading.value || productError.value)
    )
      return false;
    return true;
  });
  const emptyText = computed(() => {
    if (activeTab.value === "asset") {
      if (productLoading.value) return "搜索中…";
      if (productError.value) return "搜索服务暂不可用，请稍后重试";
      if (!keyword.value.trim())
        return "输入名称或代码，搜索基金、股票、可转债、基金经理";
      return "没有找到相关标的，试试名称或 6 位代码";
    }
    return "暂无搜索结果";
  });
  const total = computed(() =>
    activeTab.value === "asset"
      ? productRows.value.length
      : menuResultOptions.value.length
  );

  function getStorageItem(key: string): optionsItem[] {
    return storageLocal().getItem<optionsItem[]>(key) || [];
  }

  function getHistory() {
    const { history, collect } = storageKeys.value;
    historyOptions.value = [
      ...getStorageItem(history),
      ...getStorageItem(collect)
    ];
    historyPath.value = historyOptions.value[0]?.path ?? "";
  }

  async function searchProducts() {
    const q = keyword.value.trim();
    if (!q) {
      productRows.value = [];
      productPaths.value = {};
      productActiveKey.value = "";
      productError.value = false;
      productLoading.value = false;
      return;
    }
    productLoading.value = true;
    productError.value = false;
    try {
      const { data } = await searchAssets(q);
      const model = buildProductSearchModel(data || []);
      productRows.value = model.rows;
      productPaths.value = model.paths;
      productActiveKey.value = model.rows[0]?.key ?? "";
    } catch {
      productRows.value = [];
      productPaths.value = {};
      productActiveKey.value = "";
      productError.value = true;
    } finally {
      productLoading.value = false;
    }
  }

  function flatTree(arr: MenuNode[]): MenuNode[] {
    const res: MenuNode[] = [];
    function deep(items: MenuNode[]) {
      items.forEach(item => {
        res.push(item);
        item.children && deep(item.children);
      });
    }
    deep(arr);
    return res;
  }

  function searchMenus() {
    const q = keyword.value.trim().toLocaleLowerCase();
    menuResultOptions.value = flatTree(menusData.value).filter(menu =>
      q
        ? menu.meta?.title?.toLocaleLowerCase().includes(q) ||
          !isAllEmpty(match(menu.meta?.title.toLocaleLowerCase(), q))
        : false
    );
    menuActivePath.value = menuResultOptions.value[0]?.path ?? "";
  }

  const handleSearch = useDebounceFn(() => {
    if (activeTab.value === "asset") void searchProducts();
    else searchMenus();
  }, 300);

  /** 切换 tab：清空输入与临时结果，加载该 tab 自己的历史/收藏 */
  function switchTab(tab: SearchTab | string | number) {
    activeTab.value = tab === "menu" ? "menu" : "asset";
    keyword.value = "";
    productRows.value = [];
    productPaths.value = {};
    productActiveKey.value = "";
    productError.value = false;
    productLoading.value = false;
    menuResultOptions.value = [];
    menuActivePath.value = "";
    getHistory();
  }

  function handleClose() {
    visible.value = false;
    setTimeout(() => {
      productRows.value = [];
      productPaths.value = {};
      productActiveKey.value = "";
      productError.value = false;
      productLoading.value = false;
      menuResultOptions.value = [];
      menuActivePath.value = "";
      historyPath.value = "";
      keyword.value = "";
    }, 200);
  }

  function handleUp() {
    if (!visible.value) return;
    if (activeTab.value === "asset") {
      const rows = productRows.value;
      if (!rows.length) return;
      const index = rows.findIndex(item => item.key === productActiveKey.value);
      productActiveKey.value =
        rows[(index - 1 + rows.length) % rows.length].key;
      return;
    }
    const options = menuResultOptions.value.length
      ? menuResultOptions.value
      : historyOptions.value;
    if (!options.length) return;
    const currentPath = menuResultOptions.value.length
      ? menuActivePath.value
      : historyPath.value;
    const index = options.findIndex(item => item.path === currentPath);
    const prev = options[(index - 1 + options.length) % options.length].path;
    if (menuResultOptions.value.length) menuActivePath.value = prev;
    else historyPath.value = prev;
  }

  function handleDown() {
    if (!visible.value) return;
    if (activeTab.value === "asset") {
      const rows = productRows.value;
      if (!rows.length) return;
      const index = rows.findIndex(item => item.key === productActiveKey.value);
      productActiveKey.value = rows[(index + 1) % rows.length].key;
      return;
    }
    const options = menuResultOptions.value.length
      ? menuResultOptions.value
      : historyOptions.value;
    if (!options.length) return;
    const currentPath = menuResultOptions.value.length
      ? menuActivePath.value
      : historyPath.value;
    const index = options.findIndex(item => item.path === currentPath);
    const next = options[(index + 1) % options.length].path;
    if (menuResultOptions.value.length) menuActivePath.value = next;
    else historyPath.value = next;
  }

  function saveHistory(item: optionsItem) {
    const { history, collect } = storageKeys.value;
    const searchHistoryList = getStorageItem(history);
    const searchCollectList = getStorageItem(collect);
    if (searchCollectList.some(i => i.path === item.path)) return;
    const existingIndex = searchHistoryList.findIndex(
      i => i.path === item.path
    );
    if (existingIndex !== -1) searchHistoryList.splice(existingIndex, 1);
    if (searchHistoryList.length >= historyNum) searchHistoryList.pop();
    searchHistoryList.unshift({ ...item, type: HISTORY_TYPE });
    storageLocal().setItem(history, searchHistoryList);
  }

  function updateHistory() {
    const { history } = storageKeys.value;
    const list = getStorageItem(history);
    const index = list.findIndex(item => item.path === historyPath.value);
    if (index !== -1) {
      const [item] = list.splice(index, 1);
      list.unshift(item);
      storageLocal().setItem(history, list);
    }
  }

  function handleEnter() {
    if (!visible.value) return;
    if (activeTab.value === "asset") {
      const row = productRows.value.find(
        item => item.key === productActiveKey.value
      );
      const path = row ? productPaths.value[row.key] : "";
      if (!path) return;
      saveHistory(productHistoryItem(row, path, HISTORY_TYPE));
      router.push(path);
      handleClose();
      return;
    }
    const isResultOptions = menuResultOptions.value.length > 0;
    const options = isResultOptions
      ? menuResultOptions.value
      : historyOptions.value;
    const currentPath = isResultOptions
      ? menuActivePath.value
      : historyPath.value;
    if (!options.length || !currentPath) return;
    const index = options.findIndex(item => item.path === currentPath);
    if (index === -1) return;
    if (isResultOptions) {
      const menu = options[index];
      saveHistory({
        path: menu.path,
        meta: { title: menu.meta?.title, icon: menu.meta?.icon },
        type: HISTORY_TYPE
      });
    } else {
      updateHistory();
    }
    router.push(options[index].path);
    handleClose();
  }

  function handleDelete(item: optionsItem) {
    const { history, collect } = storageKeys.value;
    const key = item.type === HISTORY_TYPE ? history : collect;
    storageLocal().setItem(
      key,
      getStorageItem(key).filter(i => i.path !== item.path)
    );
    getHistory();
  }

  function handleCollect(item: optionsItem) {
    const { history, collect } = storageKeys.value;
    const searchHistoryList = getStorageItem(history).filter(
      i => i.path !== item.path
    );
    const searchCollectList = getStorageItem(collect);
    storageLocal().setItem(history, searchHistoryList);
    if (!searchCollectList.some(i => i.path === item.path)) {
      searchCollectList.unshift({ ...item, type: COLLECT_TYPE });
      storageLocal().setItem(collect, searchCollectList);
    }
    getHistory();
  }

  function handleDrag(item: dragItem) {
    const { history, collect } = storageKeys.value;
    const searchCollectList = getStorageItem(collect);
    const [reorderedItem] = searchCollectList.splice(item.oldIndex, 1);
    searchCollectList.splice(item.newIndex, 0, reorderedItem);
    storageLocal().setItem(collect, searchCollectList);
    historyOptions.value = [
      ...getStorageItem(history),
      ...getStorageItem(collect)
    ];
    historyPath.value = reorderedItem.path;
  }

  function handleProductClick(row: ProductSearchRow) {
    productActiveKey.value = row.key;
    handleEnter();
  }

  watch(visible, newValue => {
    if (newValue) getHistory();
  });

  onKeyStroke("Enter", handleEnter);
  onKeyStroke("ArrowUp", handleUp);
  onKeyStroke("ArrowDown", handleDown);

  return {
    activeTab,
    keyword,
    productRows,
    productPaths,
    productActiveKey,
    productLoading,
    productError,
    menuResultOptions,
    menuActivePath,
    historyOptions,
    historyPath,
    showProductResult,
    showMenuResult,
    showSearchHistory,
    showEmpty,
    emptyText,
    total,
    handleSearch,
    switchTab,
    handleClose,
    handleEnter,
    handleProductClick,
    handleDelete,
    handleCollect,
    handleDrag
  };
}
