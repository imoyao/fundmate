// frontend/src/layout/components/lay-search/composables/useHeaderSearch.ts
/**
 * 顶部全局搜索状态与交互（#4059 二轮体验收口）。
 *
 * - 「产品资源」走全局唯一资产检索 composable `useAssetSearch`（/api/search/assets/，含序号守卫与指数分页），
 *   只展示能直达独立详情页的品类，点击 / 回车必跳详情页；
 * - 「菜单」保留 pinyin-pro 拼音搜索，走 SegmentedControl 次级切换；
 * - 自选状态：打开弹窗 / 添加自选成功后用 `fields=lite` 拉取用户自选集合，行内展示「已自选 / 加自选」，
 *   加自选统一唤起预填好的 `AddToWatchlistModal`（支持选分组/标签，不做自动静默加入）；
 * - 搜索历史替代本地「收藏夹」（原 asset-search-collect / menu-search-collect 废弃并清理），
 *   资产历史保存类型、编码/公司、路径与自选匹配所需字段，与菜单历史隔离存储。
 */
import { match } from "pinyin-pro";
import { computed, ref, shallowRef, watch, type Ref } from "vue";
import { useRouter } from "vue-router";
import { onKeyStroke } from "@vueuse/core";
import { cloneDeep, isAllEmpty, storageLocal } from "@pureadmin/utils";
import { getConfig } from "@/config";
import { getWatchlistItems } from "@/api/watchlist";
import { useAssetSearch } from "@/composables/useAssetSearch";
import { usePermissionStoreHook } from "@/store/modules/permission";
import {
  assetHistoryToRow,
  buildAssetHistoryEntry,
  buildProductSearchModel,
  isAssetHistoryEntry,
  targetToWatchAsset,
  upsertAssetHistory,
  upsertMenuHistory,
  watchSymbolKey,
  type AssetHistoryEntry,
  type ProductSearchRow,
  type ProductSearchTarget
} from "../productSearchModel";
import type { optionsItem, SearchResultOption, SearchTab } from "../types";

interface MenuNode {
  path: string;
  meta?: { title?: string; icon?: string };
  children?: MenuNode[];
}

const MENU_HISTORY_KEY = "menu-search-history";
const ASSET_HISTORY_KEY = "asset-search-history";
const LEGACY_COLLECT_KEYS = ["asset-search-collect", "menu-search-collect"];

/** 自选全量拉取上限（per_page 后端限幅 200，最多 4 页 = 800 行，同 useWatchlistData） */
const WATCHLIST_PAGE_SIZE = 200;
const WATCHLIST_MAX_PAGES = 4;

function moveIndex(current: number, delta: number, length: number): number {
  if (!length) return -1;
  const base = current < 0 ? 0 : current;
  return (base + delta + length) % length;
}

export function useHeaderSearch(visible: Ref<boolean>) {
  const router = useRouter();
  const activeTab = ref<SearchTab>("asset");
  const keyword = ref("");
  const productActiveKey = ref("");
  const menuResultOptions = shallowRef<SearchResultOption[]>([]);
  const menuActivePath = ref("");
  const historyActiveKey = ref("");

  const assetHistory = shallowRef<AssetHistoryEntry[]>([]);
  const menuHistory = shallowRef<optionsItem[]>([]);

  const addModalOpen = ref(false);
  const pendingWatchAsset = ref<ReturnType<typeof targetToWatchAsset> | null>(
    null
  );

  const watchedSymbols = shallowRef<Set<string>>(new Set());
  let watchSeq = 0;

  const {
    loading: productLoading,
    loadingMore: productLoadingMore,
    error: productError,
    hasMore: productHasMore,
    results: assetResults,
    search: runAssetSearch,
    loadMore: runAssetLoadMore,
    clear: clearAssetSearch
  } = useAssetSearch();

  const historyNum = computed(() => {
    const n = Number(getConfig().MenuSearchHistory);
    return Number.isFinite(n) && n > 0 ? n : 10;
  });

  const productModel = computed(() =>
    buildProductSearchModel(
      assetResults.value.map(r => ({
        code: r.code,
        name: r.name,
        asset_type: r.type,
        market: r.market,
        venue: r.venue,
        extra: r.extra
      }))
    )
  );
  const productRows = computed<ProductSearchRow[]>(
    () => productModel.value.rows
  );
  const productTargets = computed(() => productModel.value.targets);

  watch(productRows, rows => {
    const keep = rows.some(row => row.key === productActiveKey.value);
    productActiveKey.value = keep
      ? productActiveKey.value
      : (rows[0]?.key ?? "");
  });

  const menusData = computed<MenuNode[]>(
    () =>
      cloneDeep(usePermissionStoreHook().wholeMenus) as unknown as MenuNode[]
  );

  const trimmedKeyword = computed(() => keyword.value.trim());
  const isAssetTab = computed(() => activeTab.value === "asset");

  const assetHistoryRows = computed<ProductSearchRow[]>(() =>
    assetHistory.value.map(assetHistoryToRow)
  );
  const assetHistoryMap = computed(
    () => new Map(assetHistory.value.map(item => [item.path, item]))
  );

  const showProductResult = computed(
    () =>
      isAssetTab.value &&
      Boolean(trimmedKeyword.value) &&
      productRows.value.length > 0
  );
  const showMenuResult = computed(
    () =>
      !isAssetTab.value &&
      Boolean(trimmedKeyword.value) &&
      menuResultOptions.value.length > 0
  );
  const showSearchHistory = computed(
    () =>
      !trimmedKeyword.value &&
      (isAssetTab.value
        ? assetHistory.value.length > 0
        : menuHistory.value.length > 0)
  );

  const emptyTitle = computed(() => {
    if (isAssetTab.value) {
      if (productLoading.value) return `正在搜索「${trimmedKeyword.value}」…`;
      if (productError.value) return "搜索服务暂不可用";
      if (trimmedKeyword.value) return "没有找到相关标的";
      return "输入名称或代码开始搜索";
    }
    return trimmedKeyword.value ? "没有找到相关菜单" : "输入菜单名称开始搜索";
  });

  const emptyHint = computed(() => {
    if (isAssetTab.value) {
      if (productLoading.value)
        return "正在检索股票、基金、ETF、可转债、指数、投顾组合与基金经理";
      if (productError.value)
        return "请检查网络连接后稍后重试，或换个关键词再试";
      if (trimmedKeyword.value)
        return "试试完整名称或代码；查找系统功能页请切到「菜单」";
      return "支持股票、基金、ETF、可转债、指数、投顾组合和基金经理";
    }
    return trimmedKeyword.value
      ? "换个菜单名称或拼音首字母试试，或切到「产品资源」搜索标的"
      : "支持中文名称与拼音首字母，如「自选」或「zx」";
  });

  const total = computed(() => {
    if (isAssetTab.value)
      return trimmedKeyword.value
        ? productRows.value.length
        : assetHistory.value.length;
    return trimmedKeyword.value
      ? menuResultOptions.value.length
      : menuHistory.value.length;
  });

  const productWatchedMap = computed<Record<string, boolean>>(() => {
    const map: Record<string, boolean> = {};
    for (const row of productRows.value) {
      const target = productTargets.value[row.key];
      if (target)
        map[row.key] = watchedSymbols.value.has(
          watchSymbolKey(target.symbol, target.assetType)
        );
    }
    return map;
  });

  const assetHistoryWatchedMap = computed<Record<string, boolean>>(() => {
    const map: Record<string, boolean> = {};
    for (const entry of assetHistory.value) {
      map[entry.path] = watchedSymbols.value.has(
        watchSymbolKey(entry.symbol, entry.assetType)
      );
    }
    return map;
  });

  function readMenuHistory(): optionsItem[] {
    const raw = storageLocal().getItem<optionsItem[]>(MENU_HISTORY_KEY) || [];
    return Array.isArray(raw)
      ? raw
          .filter(i => i && typeof i.path === "string")
          .map(i => ({ ...i, type: "history" as const }))
      : [];
  }

  function readAssetHistory(): AssetHistoryEntry[] {
    const raw = storageLocal().getItem<unknown[]>(ASSET_HISTORY_KEY) || [];
    return Array.isArray(raw) ? raw.filter(isAssetHistoryEntry) : [];
  }

  function loadHistory() {
    assetHistory.value = readAssetHistory();
    menuHistory.value = readMenuHistory();
    historyActiveKey.value = isAssetTab.value
      ? (assetHistory.value[0]?.path ?? "")
      : (menuHistory.value[0]?.path ?? "");
  }

  async function refreshWatchlist() {
    const mySeq = ++watchSeq;
    try {
      const symbols = new Set<string>();
      for (let page = 1; page <= WATCHLIST_MAX_PAGES; page += 1) {
        const res = await getWatchlistItems({
          page,
          per_page: WATCHLIST_PAGE_SIZE,
          fields: "lite"
        });
        if (mySeq !== watchSeq) return; // 已有更新的拉取，丢弃过期结果
        const batch = res.data ?? [];
        for (const item of batch) {
          if (item.id != null) {
            symbols.add(watchSymbolKey(item.symbol, item.asset_type));
          }
        }
        const totalCount = res.total ?? symbols.size;
        if (
          batch.length < WATCHLIST_PAGE_SIZE ||
          page * WATCHLIST_PAGE_SIZE >= totalCount
        )
          break;
      }
      if (mySeq === watchSeq) watchedSymbols.value = symbols;
    } catch {
      // 自选状态拉取失败不打断搜索：保留空集合，加自选弹窗自身有查重兜底
    }
  }

  function searchProducts() {
    const q = trimmedKeyword.value;
    if (!q) {
      clearAssetSearch();
      productActiveKey.value = "";
      return;
    }
    // useAssetSearch 内置 300ms 防抖与请求序号守卫，这里直接调用即可
    void runAssetSearch(q);
  }

  function flatTree(arr: MenuNode[]): MenuNode[] {
    const res: MenuNode[] = [];
    function deep(items: MenuNode[]) {
      items.forEach(item => {
        res.push(item);
        if (item.children) deep(item.children);
      });
    }
    deep(arr);
    return res;
  }

  function searchMenus() {
    const q = trimmedKeyword.value.toLocaleLowerCase();
    menuResultOptions.value = q
      ? flatTree(menusData.value).filter(menu => {
          const title = menu.meta?.title?.toLocaleLowerCase() || "";
          if (!title) return false;
          return (
            title.includes(q) ||
            !isAllEmpty(match(title.toLocaleLowerCase(), q))
          );
        })
      : [];
    menuActivePath.value = menuResultOptions.value[0]?.path ?? "";
  }

  function handleSearch() {
    if (isAssetTab.value) searchProducts();
    else searchMenus();
  }

  function switchTab(tab: SearchTab | string | number) {
    const next: SearchTab = tab === "menu" ? "menu" : "asset";
    activeTab.value = next;
    keyword.value = "";
    clearAssetSearch();
    menuResultOptions.value = [];
    menuActivePath.value = "";
    productActiveKey.value = "";
    loadHistory();
  }

  function resetTransient() {
    keyword.value = "";
    clearAssetSearch();
    productActiveKey.value = "";
    menuResultOptions.value = [];
    menuActivePath.value = "";
    historyActiveKey.value = "";
    addModalOpen.value = false;
    pendingWatchAsset.value = null;
  }

  /** 打开弹窗跳转到详情页 / 菜单 / 自选页的统一出口 */
  function navigateTo(path: string) {
    if (!path) return;
    visible.value = false;
    void router.push(path).catch(() => {});
  }

  function openProductRow(row: ProductSearchRow) {
    const target = productTargets.value[row.key];
    if (!target?.path) return;
    const entry = buildAssetHistoryEntry(row, target);
    const next = upsertAssetHistory(
      assetHistory.value,
      entry,
      historyNum.value
    );
    storageLocal().setItem(ASSET_HISTORY_KEY, next);
    assetHistory.value = next;
    navigateTo(target.path);
  }

  function openAssetHistoryRow(row: ProductSearchRow) {
    const entry = assetHistoryMap.value.get(row.key);
    if (!entry) return;
    const next = upsertAssetHistory(
      assetHistory.value,
      entry,
      historyNum.value
    );
    storageLocal().setItem(ASSET_HISTORY_KEY, next);
    assetHistory.value = next;
    navigateTo(entry.path);
  }

  function openMenu(item: {
    path: string;
    meta?: { title?: string; icon?: string };
  }) {
    if (!item.path) return;
    const next = upsertMenuHistory(
      menuHistory.value,
      item.path,
      { title: item.meta?.title, icon: item.meta?.icon },
      historyNum.value
    );
    storageLocal().setItem(MENU_HISTORY_KEY, next);
    menuHistory.value = next;
    navigateTo(item.path);
  }

  function deleteAssetHistory(path: string) {
    const next = assetHistory.value.filter(item => item.path !== path);
    storageLocal().setItem(ASSET_HISTORY_KEY, next);
    assetHistory.value = next;
    historyActiveKey.value = next[0]?.path ?? "";
  }

  function deleteMenuHistory(path: string) {
    const next = menuHistory.value.filter(item => item.path !== path);
    storageLocal().setItem(MENU_HISTORY_KEY, next);
    menuHistory.value = next;
    historyActiveKey.value = next[0]?.path ?? "";
  }

  function clearHistory() {
    if (isAssetTab.value) {
      storageLocal().setItem(ASSET_HISTORY_KEY, []);
      assetHistory.value = [];
    } else {
      storageLocal().setItem(MENU_HISTORY_KEY, []);
      menuHistory.value = [];
    }
    historyActiveKey.value = "";
  }

  /** 从历史行或搜索结果行解析加自选目标（历史行的 key 是 path） */
  function resolveTarget(
    row: ProductSearchRow
  ): ProductSearchTarget | undefined {
    if (productTargets.value[row.key]) return productTargets.value[row.key];
    const entry = assetHistoryMap.value.get(row.key);
    if (!entry) return undefined;
    return {
      symbol: entry.symbol,
      name: entry.name,
      assetType: entry.assetType,
      market: entry.market,
      venue: entry.venue,
      path: entry.path
    };
  }

  function openAddWatch(row: ProductSearchRow) {
    const target = resolveTarget(row);
    if (!target) return;
    pendingWatchAsset.value = targetToWatchAsset(target);
    addModalOpen.value = true;
  }

  function handleWatchSubmitted() {
    addModalOpen.value = false;
    void refreshWatchlist();
  }

  function openWatchlistPage() {
    addModalOpen.value = false;
    navigateTo("/watchlist");
  }

  function loadMoreProducts() {
    if (!productHasMore.value || productLoadingMore.value) return;
    void runAssetLoadMore();
  }

  /** 当前列表（结果或历史）的统一键列表，供 ↑↓ 循环移动 */
  function activeListKeys(): { keys: string[]; current: string } {
    if (isAssetTab.value) {
      if (trimmedKeyword.value)
        return {
          keys: productRows.value.map(r => r.key),
          current: productActiveKey.value
        };
      return {
        keys: assetHistoryRows.value.map(r => r.key),
        current: historyActiveKey.value
      };
    }
    if (trimmedKeyword.value)
      return {
        keys: menuResultOptions.value.map(r => r.path),
        current: menuActivePath.value
      };
    return {
      keys: menuHistory.value.map(r => r.path),
      current: historyActiveKey.value
    };
  }

  function applyActiveKey(key: string) {
    if (isAssetTab.value) {
      if (trimmedKeyword.value) productActiveKey.value = key;
      else historyActiveKey.value = key;
      return;
    }
    if (trimmedKeyword.value) menuActivePath.value = key;
    else historyActiveKey.value = key;
  }

  function isBlockedKeyEvent(e?: KeyboardEvent): boolean {
    if (!visible.value || addModalOpen.value || e?.defaultPrevented)
      return true;
    return false;
  }

  function handleUp(e?: KeyboardEvent) {
    if (isBlockedKeyEvent(e)) return;
    const { keys, current } = activeListKeys();
    if (!keys.length) return;
    e?.preventDefault();
    const idx = keys.indexOf(current);
    applyActiveKey(keys[moveIndex(idx, -1, keys.length)]);
  }

  function handleDown(e?: KeyboardEvent) {
    if (isBlockedKeyEvent(e)) return;
    const { keys, current } = activeListKeys();
    if (!keys.length) return;
    e?.preventDefault();
    const idx = keys.indexOf(current);
    applyActiveKey(keys[moveIndex(idx, 1, keys.length)]);
  }

  function handleEnter(e?: KeyboardEvent) {
    if (isBlockedKeyEvent(e)) return;
    // 焦点落在按钮（加自选星标 / 删除历史 / 分段切换等）上时，交给按钮自身的 click，防双重触发
    const target = e?.target as HTMLElement | null | undefined;
    if (target?.closest?.("button, [role='button'], a")) return;

    if (showSearchHistory.value) {
      if (isAssetTab.value) {
        const row = assetHistoryRows.value.find(
          r => r.key === historyActiveKey.value
        );
        if (row) openAssetHistoryRow(row);
        return;
      }
      const item = menuHistory.value.find(
        m => m.path === historyActiveKey.value
      );
      if (item) openMenu(item);
      return;
    }

    if (showProductResult.value) {
      const row =
        productRows.value.find(r => r.key === productActiveKey.value) ||
        productRows.value[0];
      if (row) openProductRow(row);
      return;
    }

    if (showMenuResult.value) {
      const item =
        menuResultOptions.value.find(m => m.path === menuActivePath.value) ||
        menuResultOptions.value[0];
      if (item) openMenu(item);
    }
  }

  watch(visible, val => {
    if (val) {
      // 旧版「本地收藏夹」键废弃清理（只执行清理，不读取其内容）
      for (const key of LEGACY_COLLECT_KEYS) storageLocal().removeItem(key);
      loadHistory();
      void refreshWatchlist();
    } else {
      resetTransient();
    }
  });

  onKeyStroke("Enter", e => handleEnter(e));
  onKeyStroke("ArrowUp", e => handleUp(e));
  onKeyStroke("ArrowDown", e => handleDown(e));

  return {
    activeTab,
    keyword,
    productRows,
    productActiveKey,
    productLoading,
    productHasMore,
    productLoadingMore,
    menuResultOptions,
    menuActivePath,
    assetHistoryRows,
    menuHistory,
    historyActiveKey,
    watchedSymbols,
    productWatchedMap,
    assetHistoryWatchedMap,
    showProductResult,
    showMenuResult,
    showSearchHistory,
    emptyTitle,
    emptyHint,
    total,
    addModalOpen,
    pendingWatchAsset,
    handleSearch,
    switchTab,
    loadHistory,
    handleEnter,
    openProductRow,
    openAssetHistoryRow,
    openMenu,
    deleteAssetHistory,
    deleteMenuHistory,
    clearHistory,
    openAddWatch,
    handleWatchSubmitted,
    openWatchlistPage,
    loadMoreProducts
  };
}
