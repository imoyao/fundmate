/**
 * 自选列表并发请求竞态回归（用户实报「筛了基金经理，往下滑动后列表又变成
 * 混杂所有类型」）。
 *
 * 缺陷本体：fetchData 没有请求序号。筛选变化 / 翻页 / 搜索防抖 / 刷新 / 行操作
 * 任一两条并发时，先发起的那条带的是旧筛选条件；若它后到，就会用未筛选的
 * 数据覆盖新筛选的结果——胶囊还高亮「基金经理」，表格却是所有类型。
 *
 * 这里用可控 Promise 精确制造「旧请求后到」，钉住「只有最后一次请求能写状态」。
 */
import { ref } from "vue";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { useWatchlistGroups } from "@/composables/useWatchlistGroups";
import { useWatchlistTags } from "@/composables/useWatchlistTags";
import {
  useWatchlistData,
  type WatchlistToolbarState
} from "@/composables/useWatchlistData";
import type { WatchlistItem } from "@/api/watchlist";

const m = vi.hoisted(() => ({
  getItems: vi.fn(),
  getGroups: vi.fn(),
  getTags: vi.fn(),
  error: vi.fn()
}));

vi.mock("@/api/watchlist", () => ({
  getWatchlistItems: m.getItems,
  getWatchlistGroups: m.getGroups,
  getWatchlistTags: m.getTags,
  updateWatchlistItem: vi.fn(),
  deleteWatchlistItem: vi.fn(),
  removeItemFromGroup: vi.fn(),
  addItemToGroup: vi.fn()
}));
vi.mock("@/api/assetMetadata", () => ({
  upsertAssetMetadata: vi.fn(),
  getAssetMetadata: vi.fn()
}));
vi.mock("element-plus", () => ({
  ElMessage: { success: vi.fn(), error: m.error },
  ElMessageBox: { confirm: vi.fn() }
}));
vi.mock("@/utils/localforage", () => ({
  localForage: () => ({ getItem: vi.fn(), setItem: vi.fn() })
}));

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function makeToolbar(): WatchlistToolbarState {
  return {
    searchKeyword: ref(""),
    currentView: ref("all"),
    selectedAssetTypes: ref<string[]>([]),
    batchMode: ref(false),
    selectedItems: ref<WatchlistItem[]>([]),
    batchMoveGroupId: ref(undefined)
  };
}

function row(type: string): WatchlistItem {
  return {
    id: 1,
    symbol: `MGR_${type}`,
    name: type,
    asset_type: type,
    status: "WATCHING"
  } as unknown as WatchlistItem;
}

beforeEach(() => {
  setActivePinia(createPinia());
  vi.clearAllMocks();
  m.getGroups.mockResolvedValue({ data: [] });
  m.getTags.mockResolvedValue({ data: [] });
});

describe("fetchData 只让最后一次请求写回状态", () => {
  it("旧请求（无筛选）后到，不得覆盖新请求（基金经理）的结果", async () => {
    const pending: Array<ReturnType<typeof deferred>> = [];
    m.getItems.mockImplementation(() => {
      const d = deferred();
      pending.push(d);
      return d.promise;
    });

    const toolbar = makeToolbar();
    const data = useWatchlistData(
      useWatchlistGroups(),
      useWatchlistTags(),
      toolbar
    );
    data.currentPage.value = 1;

    // 请求 A：旧筛选（空）；每次 fetchData 发 2 个请求（页 + 全量 lite）
    const oldFetch = data.fetchData();
    expect(pending).toHaveLength(2);

    // 用户点「基金经理」胶囊 → 新筛选立即生效并发起请求 B
    toolbar.selectedAssetTypes.value = ["manager"];
    const newFetch = data.fetchData();
    expect(pending).toHaveLength(4);

    const managerRows = [row("manager")];
    const allRows = [row("stock"), row("fund"), row("manager")];

    // B 先返回：列表只剩经理
    pending[2].resolve({ data: managerRows, total: 1 });
    pending[3].resolve({ data: managerRows, total: 1 });
    await newFetch;
    expect(data.items.value).toEqual(managerRows);

    // A 后返回：带的是未筛选的全量，必须被丢弃
    pending[0].resolve({ data: allRows, total: 3 });
    pending[1].resolve({ data: allRows, total: 3 });
    await oldFetch;

    expect(data.items.value).toEqual(managerRows);
    expect(data.allItems.value).toEqual(managerRows);
    expect(data.totalItems.value).toBe(1);
    expect(data.loading.value).toBe(false);
  });

  it("翻页插队不丢弃仍在途的筛选全量结果（汇总条数据源）", async () => {
    const pending: Array<ReturnType<typeof deferred>> = [];
    m.getItems.mockImplementation(() => {
      const d = deferred();
      pending.push(d);
      return d.promise;
    });

    const toolbar = makeToolbar();
    const data = useWatchlistData(
      useWatchlistGroups(),
      useWatchlistTags(),
      toolbar
    );
    toolbar.selectedAssetTypes.value = ["manager"];

    // A：筛选刷新（页 + 全量）；B：紧随其后的纯翻页（只拉页）
    const refreshFetch = data.fetchData();
    const pageFetch = data.fetchData(false);
    expect(pending).toHaveLength(3);

    const managerRows = [row("manager")];
    const page2Rows = [row("manager-2")];

    // B 先返回：当前页是第 2 页
    pending[2].resolve({ data: page2Rows, total: 2 });
    await pageFetch;
    expect(data.items.value).toEqual(page2Rows);

    // A 后返回：页那份过期不能覆盖第 2 页，但全量那份仍应写入
    pending[0].resolve({ data: managerRows, total: 1 });
    pending[1].resolve({ data: managerRows, total: 1 });
    await refreshFetch;

    expect(data.items.value).toEqual(page2Rows);
    expect(data.allItems.value).toEqual(managerRows);
    expect(data.loading.value).toBe(false);
  });

  it("过期请求失败不弹错误提示、不提前撤掉 loading", async () => {
    const pending: Array<ReturnType<typeof deferred>> = [];
    m.getItems.mockImplementation(() => {
      const d = deferred();
      pending.push(d);
      return d.promise;
    });

    const toolbar = makeToolbar();
    const data = useWatchlistData(
      useWatchlistGroups(),
      useWatchlistTags(),
      toolbar
    );

    const oldFetch = data.fetchData();
    const newFetch = data.fetchData();

    // 新请求先失败：错误提示只出一次；旧请求后成功也不能覆盖 loading
    pending[2].reject(new Error("new failed"));
    pending[3].reject(new Error("new failed"));
    await newFetch;
    expect(m.error).toHaveBeenCalledTimes(1);

    pending[0].resolve({ data: [row("stock")], total: 1 });
    pending[1].resolve({ data: [row("stock")], total: 1 });
    await oldFetch;

    expect(m.error).toHaveBeenCalledTimes(1);
    expect(data.items.value).toEqual([]);
    expect(data.loading.value).toBe(false);
  });
});
