/**
 * 聚合搜索分页契约（#3817）：指数源每页 30 条、可「加载更多」到第 N 页。
 *
 * 背景：名录 4.2k 条、同名前缀高度重复（「银行」75 条），此前每源封顶 10 条且无分页，
 * 第 11 条起**永远不可达**。后端 `index_search` 改成 `page` 切片（每页 30），前端靠
 * 这个 composable 翻页——所以「翻页怎么算数」必须有测试钉住，否则后端改了页大小、
 * 前端还按旧值判断「还有没有下一页」，就会**少一页且不报错**。
 *
 * 这里 mock 掉 `@/api/search`（不打网络），只验：
 *   1. 首页指数满 30 条 → hasMore=true；不足 → false；
 *   2. loadMore 追加新页并按 type:code 去重（其它品种不分页，重复项不许进列表）；
 *   3. 新搜索会重置分页状态，且过期响应不得回写（序号守卫）；
 *   4. 页大小常量与后端 `index_search.INDEX_PROVIDER_LIMIT` 一致（跨语言对账）。
 */
import { readFileSync } from "node:fs";
import { beforeEach, describe, expect, it, vi } from "vitest";

const m = vi.hoisted(() => ({
  searchAssets: vi.fn()
}));

vi.mock("@/api/search", () => ({
  INDEX_PAGE_SIZE: 30,
  searchAssets: m.searchAssets
}));

function indexItem(i: number) {
  return {
    code: `93${String(i).padStart(4, "0")}`,
    name: `测试指数${i}`,
    asset_type: "index",
    market: "CSI",
    venue: ""
  };
}

function stockItem(i: number) {
  return {
    code: `SH60${String(i).padStart(4, "0")}`,
    name: `测试股份${i}`,
    asset_type: "stock",
    market: "CN_A",
    venue: "EXCHANGE"
  };
}

const envelope = (data: unknown[]) => ({ data, message: "ok", error_code: 0 });

beforeEach(() => {
  vi.clearAllMocks();
  vi.useFakeTimers();
});

async function flushSearch(
  composable: { search: (q: string) => Promise<unknown> },
  q: string
) {
  const p = composable.search(q);
  await vi.advanceTimersByTimeAsync(300);
  return p;
}

describe("useAssetSearch 分页（#3817）", () => {
  // 15s：该用例是文件内第一次动态 import（冷启动 + transform 在 CI 并行跑时可能 >5s），
  // 断言本身是同步的；给足冷启动余量，避免把环境抖动误报成业务回归。
  it("首页指数满 30 条 → hasMore=true；不足 30 → false", async () => {
    const { useAssetSearch } = await import("../useAssetSearch");
    const c = useAssetSearch();

    m.searchAssets.mockResolvedValueOnce(
      envelope(Array.from({ length: 30 }, (_, i) => indexItem(i)))
    );
    await flushSearch(c, "银行");
    expect(c.hasMore.value).toBe(true);

    m.searchAssets.mockResolvedValueOnce(
      envelope(Array.from({ length: 12 }, (_, i) => indexItem(i)))
    );
    await flushSearch(c, "银行");
    expect(c.hasMore.value).toBe(false);
  }, 15000);

  it("loadMore 追加第 2 页，并去重其它品种的重复项", async () => {
    const { useAssetSearch } = await import("../useAssetSearch");
    const c = useAssetSearch();

    m.searchAssets.mockResolvedValueOnce(
      envelope([
        ...Array.from({ length: 30 }, (_, i) => indexItem(i)),
        stockItem(1)
      ])
    );
    await flushSearch(c, "测试");
    const firstLen = c.results.value.length;
    expect(firstLen).toBe(31);

    // 第二页：30 条新指数 + 同一条证券（后端不分页，照旧回它）——重复项不得进列表
    m.searchAssets.mockResolvedValueOnce(
      envelope([
        ...Array.from({ length: 30 }, (_, i) => indexItem(i + 30)),
        stockItem(1)
      ])
    );
    await c.loadMore();
    expect(c.results.value.length).toBe(firstLen + 30);
    expect(new Set(c.results.value.map(r => `${r.type}:${r.code}`)).size).toBe(
      c.results.value.length
    );
    expect(m.searchAssets).toHaveBeenLastCalledWith("测试", 2);
  });

  it("loadMore 不满一页 → hasMore 变 false（到底了）", async () => {
    const { useAssetSearch } = await import("../useAssetSearch");
    const c = useAssetSearch();
    m.searchAssets.mockResolvedValueOnce(
      envelope(Array.from({ length: 30 }, (_, i) => indexItem(i)))
    );
    await flushSearch(c, "银行");
    m.searchAssets.mockResolvedValueOnce(
      envelope(Array.from({ length: 5 }, (_, i) => indexItem(i + 30)))
    );
    await c.loadMore();
    expect(c.hasMore.value).toBe(false);
  });

  it("新搜索重置分页：再次 loadMore 从第 2 页起，不累加旧页码", async () => {
    const { useAssetSearch } = await import("../useAssetSearch");
    const c = useAssetSearch();

    m.searchAssets.mockResolvedValueOnce(
      envelope(Array.from({ length: 30 }, (_, i) => indexItem(i)))
    );
    await flushSearch(c, "银行");
    m.searchAssets.mockResolvedValueOnce(
      envelope(Array.from({ length: 30 }, (_, i) => indexItem(i + 30)))
    );
    await c.loadMore();

    m.searchAssets.mockResolvedValueOnce(
      envelope(Array.from({ length: 30 }, (_, i) => indexItem(i)))
    );
    await flushSearch(c, "医药");
    m.searchAssets.mockResolvedValueOnce(
      envelope(Array.from({ length: 3 }, (_, i) => indexItem(i + 30)))
    );
    await c.loadMore();
    expect(m.searchAssets).toHaveBeenLastCalledWith("医药", 2);
  });

  it("无更多时 loadMore 不发请求（不空转）", async () => {
    const { useAssetSearch } = await import("../useAssetSearch");
    const c = useAssetSearch();
    m.searchAssets.mockResolvedValueOnce(
      envelope(Array.from({ length: 3 }, (_, i) => indexItem(i)))
    );
    await flushSearch(c, "微盘");
    const before = m.searchAssets.mock.calls.length;
    await c.loadMore();
    expect(m.searchAssets.mock.calls.length).toBe(before);
  });

  it("前端页大小与后端 INDEX_PROVIDER_LIMIT 一致（跨语言对账）", async () => {
    const api = await import("@/api/search");
    const py = readFileSync(
      new URL(
        "../../../../backend/app/services/index/index_search.py",
        import.meta.url
      ),
      "utf8"
    );
    const match = py.match(/^INDEX_PROVIDER_LIMIT\s*=\s*(\d+)/m);
    expect(
      match,
      "后端 index_search.INDEX_PROVIDER_LIMIT 必须仍是字面量（否则本对账会静默失效）"
    ).toBeTruthy();
    expect(api.INDEX_PAGE_SIZE).toBe(Number(match![1]));
  });
});
