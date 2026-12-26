// frontend/src/layout/components/lay-search/__tests__/useHeaderSearch.spec.ts
// #4059 二轮体验收口：useHeaderSearch 的跳转、历史、自选状态与键盘交互契约（node 环境纯逻辑测试）。
import { beforeEach, describe, expect, it, vi } from "vitest";
import { nextTick, ref } from "vue";

const m = vi.hoisted(() => {
  const storageData: Record<string, unknown> = {};
  return {
    storageData,
    pushMock: vi.fn(() => Promise.resolve()),
    getWatchlistItems: vi.fn(),
    searchAssets: vi.fn(),
    keyHandlers: {} as Record<string, (e?: KeyboardEvent) => void>
  };
});

vi.mock("vue-router", () => ({
  useRouter: () => ({ push: m.pushMock })
}));

vi.mock("@vueuse/core", () => ({
  onKeyStroke: (key: string, cb: (e?: KeyboardEvent) => void) => {
    m.keyHandlers[key] = cb;
  }
}));

vi.mock("@pureadmin/utils", () => ({
  cloneDeep: <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T,
  isAllEmpty: (v: unknown) => !Array.isArray(v) || v.length === 0,
  storageLocal: () => ({
    getItem: (k: string) => (k in m.storageData ? m.storageData[k] : null),
    setItem: (k: string, v: unknown) => {
      m.storageData[k] = JSON.parse(JSON.stringify(v)) as unknown;
    },
    removeItem: (k: string) => {
      delete m.storageData[k];
    }
  })
}));

vi.mock("@/config", () => ({
  getConfig: () => ({ MenuSearchHistory: 5 })
}));

vi.mock("@/store/modules/permission", () => ({
  usePermissionStoreHook: () => ({
    wholeMenus: [
      { path: "/watchlist", meta: { title: "自选总览", icon: "ep:star" } }
    ]
  })
}));

vi.mock("@/api/watchlist", () => ({
  getWatchlistItems: m.getWatchlistItems
}));

vi.mock("@/api/search", () => ({
  INDEX_PAGE_SIZE: 30,
  searchAssets: m.searchAssets
}));

vi.mock("element-plus", () => ({
  ElMessage: { warning: vi.fn() }
}));

import { useHeaderSearch } from "../composables/useHeaderSearch";

const flush = async () => {
  await nextTick();
  await Promise.resolve();
};

async function runSearch(q: string) {
  const visible = ref(true);
  const c = useHeaderSearch(visible);
  c.keyword.value = q;
  c.handleSearch();
  await vi.advanceTimersByTimeAsync(350);
  await flush();
  return { c, visible };
}

const STOCK = {
  code: "SH600519",
  name: "贵州茅台",
  asset_type: "stock",
  market: "CN_A",
  venue: "EXCHANGE"
};
const FUND = {
  code: "004369",
  name: "某基金",
  asset_type: "fund",
  market: "CN_A",
  venue: "OTC"
};
const MGR = {
  code: "MGR_ABCDEF123456",
  name: "梁辰",
  asset_type: "manager",
  market: "",
  venue: "",
  extra: { company: "易方达基金" }
};

beforeEach(() => {
  vi.useFakeTimers();
  for (const k of Object.keys(m.storageData)) delete m.storageData[k];
  m.pushMock.mockClear();
  m.searchAssets.mockReset();
  m.getWatchlistItems.mockReset();
  m.getWatchlistItems.mockResolvedValue({ data: [], total: 0 });
});

describe("useHeaderSearch（#4059 二轮）", () => {
  it("点击任意搜索结果直接跳详情页：不依赖当前 activeKey（修复全列表 navigable 连坐失效）", async () => {
    m.searchAssets.mockResolvedValueOnce({
      data: [STOCK, FUND],
      message: "ok",
      error_code: 0
    });
    const { c } = await runSearch("基金");
    expect(c.productRows.value).toHaveLength(2);
    expect(c.productActiveKey.value).toBe(c.productRows.value[0].key);

    // 直接点击第二行（当前高亮仍是第一行），也必须跳第二行
    c.openProductRow(c.productRows.value[1]);
    await flush();
    expect(m.pushMock).toHaveBeenCalledWith("/fund/004369");
    expect(c.keyword.value).toBe(""); // 跳转后弹窗关闭并重置
  });

  it("含无详情页品类时只产出可跳转行，不出现死行", async () => {
    m.searchAssets.mockResolvedValueOnce({
      data: [
        {
          code: "BC1",
          name: "银行理财A",
          asset_type: "bank_wealth",
          market: "",
          venue: "OTC"
        },
        STOCK
      ],
      message: "ok",
      error_code: 0
    });
    const { c } = await runSearch("测试");
    expect(c.productRows.value).toHaveLength(1);
    c.openProductRow(c.productRows.value[0]);
    await flush();
    expect(m.pushMock).toHaveBeenCalledWith("/stock/SH600519");
  });

  it("历史记录类型与编码，点击历史跳转并置顶；打开时清理旧收藏键并过滤旧格式历史", async () => {
    m.storageData["asset-search-history"] = [
      { path: "/fund/999999", type: "history", meta: { title: "旧格式" } }
    ];
    m.storageData["asset-search-collect"] = [{ path: "/x" }];
    m.searchAssets.mockResolvedValueOnce({
      data: [FUND, MGR],
      message: "ok",
      error_code: 0
    });
    const visible = ref(false);
    const c = useHeaderSearch(visible);
    visible.value = true;
    await flush();
    // 旧格式历史被过滤，旧收藏键被清除
    expect(c.assetHistoryRows.value).toEqual([]);
    expect("asset-search-collect" in m.storageData).toBe(false);

    c.keyword.value = "基";
    c.handleSearch();
    await vi.advanceTimersByTimeAsync(350);
    await flush();
    c.openProductRow(c.productRows.value[1]); // 经理
    await flush();
    expect(m.pushMock).toHaveBeenLastCalledWith("/manager/MGR_abcdef123456");

    // 再开弹窗搜基金加入历史，然后不搜直接点历史第一条跳转
    const fundModel = (
      await import("../productSearchModel")
    ).buildProductSearchModel([FUND]);
    const stored = m.storageData["asset-search-history"] as Array<
      Record<string, unknown>
    >;
    expect(stored).toHaveLength(1);
    expect(stored[0]).toMatchObject({
      assetType: "manager",
      typeLabel: "基金经理",
      sub: "易方达基金"
    });
    expect(fundModel.rows[0].sub).toBe("004369");

    visible.value = true;
    await flush();
    expect(c.showSearchHistory.value).toBe(true);
    expect(c.assetHistoryRows.value[0].typeKey).toBe("manager");
    c.openAssetHistoryRow(c.assetHistoryRows.value[0]);
    await flush();
    expect(m.pushMock).toHaveBeenLastCalledWith("/manager/MGR_abcdef123456");
  });

  it("自选状态：搜索结果与历史都标出已自选；经理 MGR_ 大小写也能匹配上", async () => {
    m.getWatchlistItems.mockResolvedValue({
      data: [
        { id: 1, symbol: "SH600519", asset_type: "stock" },
        { id: 2, symbol: "MGR_abcdef123456", asset_type: "manager" },
        { id: null, symbol: "000001", asset_type: "fund" } // 非自选记录行不算
      ],
      total: 3
    });
    m.searchAssets.mockResolvedValueOnce({
      data: [STOCK, FUND, MGR],
      message: "ok",
      error_code: 0
    });
    const visible = ref(false);
    const c = useHeaderSearch(visible);
    visible.value = true;
    await flush();
    await vi.runOnlyPendingTimersAsync();
    await flush();

    c.keyword.value = "股";
    c.handleSearch();
    await vi.advanceTimersByTimeAsync(350);
    await flush();

    expect(c.productWatchedMap.value[c.productRows.value[0].key]).toBe(true);
    expect(c.productWatchedMap.value[c.productRows.value[1].key]).toBe(false);
    expect(c.productWatchedMap.value[c.productRows.value[2].key]).toBe(true);
  });

  it("加自选不做静默自动落库：点星打开预填的加自选弹窗，提交后刷新自选状态", async () => {
    m.searchAssets.mockResolvedValueOnce({
      data: [FUND],
      message: "ok",
      error_code: 0
    });
    const { c } = await runSearch("基金");
    const row = c.productRows.value[0];

    c.openAddWatch(row);
    expect(c.addModalOpen.value).toBe(true);
    expect(c.pendingWatchAsset.value).toMatchObject({
      symbol: "004369",
      type: "fund",
      venue: "OTC",
      name: "某基金"
    });
    expect(m.pushMock).not.toHaveBeenCalled(); // 没跳走、没自动加完

    // 模拟加自选成功后服务端已有该自选
    m.getWatchlistItems.mockResolvedValueOnce({
      data: [{ id: 9, symbol: "004369", asset_type: "fund" }],
      total: 1
    });
    c.handleWatchSubmitted();
    expect(c.addModalOpen.value).toBe(false);
    await vi.advanceTimersByTimeAsync(10);
    await flush();
    expect(c.productWatchedMap.value[row.key]).toBe(true);
  });

  it("键盘：输入框按 Enter 跳当前高亮行；焦点在按钮上按 Enter 不重复跳转；子弹窗开着时全部忽略", async () => {
    m.searchAssets.mockResolvedValueOnce({
      data: [STOCK, FUND],
      message: "ok",
      error_code: 0
    });
    await runSearch("股");
    const inputTarget = { closest: () => null } as unknown as EventTarget;
    m.keyHandlers.Enter({ target: inputTarget } as KeyboardEvent);
    await flush();
    expect(m.pushMock).toHaveBeenCalledTimes(1);

    m.pushMock.mockClear();
    const btnTarget = { closest: () => ({}) } as unknown as EventTarget;
    m.keyHandlers.Enter({ target: btnTarget } as KeyboardEvent);
    await flush();
    expect(m.pushMock).not.toHaveBeenCalled();

    // 重新打开并打开加自选子弹窗：Enter / ↑↓ 都不穿透底层搜索弹窗
    m.searchAssets.mockResolvedValueOnce({
      data: [STOCK, FUND],
      message: "ok",
      error_code: 0
    });
    const { c: c2 } = await runSearch("股");
    c2.openAddWatch(c2.productRows.value[0]);
    m.keyHandlers.Enter({ target: inputTarget } as KeyboardEvent);
    m.keyHandlers.ArrowDown({
      preventDefault: () => {},
      target: inputTarget
    } as unknown as KeyboardEvent);
    expect(m.pushMock).not.toHaveBeenCalled();
    expect(c2.productActiveKey.value).toBe(c2.productRows.value[0].key);
  });

  it("空关键词时 ↑↓ 在历史条目间循环，Enter 打开高亮的那条历史", async () => {
    m.storageData["asset-search-history"] = [
      {
        path: "/fund/004369",
        symbol: "004369",
        assetType: "fund",
        market: "CN_A",
        venue: "OTC",
        name: "某基金",
        sub: "004369",
        typeLabel: "基金"
      },
      {
        path: "/stock/SH600519",
        symbol: "SH600519",
        assetType: "stock",
        market: "CN_A",
        venue: "EXCHANGE",
        name: "贵州茅台",
        sub: "SH600519",
        typeLabel: "股票"
      }
    ];
    const visible = ref(false);
    const c = useHeaderSearch(visible);
    visible.value = true;
    await flush();

    expect(c.historyActiveKey.value).toBe("/fund/004369");
    const e = {
      preventDefault: () => {},
      target: null
    } as unknown as KeyboardEvent;
    m.keyHandlers.ArrowDown(e);
    expect(c.historyActiveKey.value).toBe("/stock/SH600519");
    m.keyHandlers.Enter(e);
    await flush();
    expect(m.pushMock).toHaveBeenLastCalledWith("/stock/SH600519");
  });
});
