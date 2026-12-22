/**
 * useNavCache 的取数链路回归网（2026-12-22 换实现后）。
 *
 * 锁四件事：
 * 1. 缓存命中不发请求（同一个日期重复打开页面零请求）；
 * 2. 未命中走**一次**批量端点请求（`POST /api/funds/nav/resolve/`），不再按 code 打源；
 * 3. `mode` 透传：默认 `exact`（导入 / 记账按交易日取净值，不允许「≤date 最近一条」顶替）；
 * 4. 后端失败返回已命中的部分、**不抛**（调用方按「没有数据」处理）。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  resolveFundNavBatch: vi.fn()
}));

vi.mock("@/api/funds", () => ({
  resolveFundNavBatch: (...args: unknown[]) =>
    mocks.resolveFundNavBatch(...args)
}));

import { navCache } from "../useNavCache";

/**
 * vitest 是 node 环境、没有 localStorage；被测代码用的是**裸全局** `localStorage`，
 * 故这里挂 `vi.stubGlobal("localStorage", …)`（不是 `window.localStorage`）。
 */
const store = new Map<string, string>();
vi.stubGlobal("localStorage", {
  getItem: (k: string) => store.get(k) ?? null,
  setItem: (k: string, v: string) => {
    store.set(k, v);
  },
  removeItem: (k: string) => {
    store.delete(k);
  },
  key: (i: number) => Array.from(store.keys())[i] ?? null,
  get length() {
    return store.size;
  }
});

function clearNavKeys() {
  for (const key of Array.from(store.keys())) {
    if (key.startsWith("nav:")) store.delete(key);
  }
}

const hit = (
  code: string,
  nav: number,
  navDate = "2020-05-08",
  exact = false
) => ({
  fund_code: code,
  unit_nav: nav,
  nav_date: navDate,
  exact,
  source: "eastmoney"
});

describe("useNavCache：本地缓存 → 后端统一解析", () => {
  beforeEach(() => {
    mocks.resolveFundNavBatch.mockReset();
    clearNavKeys();
  });

  it("未命中 ⇒ 一次批量请求，按 code 回填", async () => {
    mocks.resolveFundNavBatch.mockResolvedValue({
      data: [hit("006717", 1.1761), hit("000001", 1.025)]
    });

    const navs = await navCache.getNavs(["006717", "000001"], "2020-05-09");

    expect(mocks.resolveFundNavBatch).toHaveBeenCalledTimes(1);
    expect(mocks.resolveFundNavBatch).toHaveBeenCalledWith(
      ["006717", "000001"],
      "2020-05-09",
      "exact"
    );
    expect(navs).toEqual({ "006717": 1.1761, "000001": 1.025 });
  });

  it("缓存命中 ⇒ 不再发请求", async () => {
    mocks.resolveFundNavBatch.mockResolvedValue({
      data: [hit("006717", 1.1761)]
    });
    await navCache.getNavs(["006717"], "2020-05-09");

    mocks.resolveFundNavBatch.mockClear();
    const again = await navCache.getNavs(["006717"], "2020-05-09");

    expect(mocks.resolveFundNavBatch).not.toHaveBeenCalled();
    expect(again["006717"]).toBe(1.1761);
  });

  it("元数据保留净值日与 exact（供跨日提示）", async () => {
    mocks.resolveFundNavBatch.mockResolvedValue({
      data: [hit("006717", 1.1761, "2020-05-08", false)]
    });

    const detailed = await navCache.getNavsWithMeta(["006717"], "2020-05-09");

    expect(detailed["006717"].nav_date).toBe("2020-05-08");
    expect(detailed["006717"].exact).toBe(false);
  });

  it("at_or_before 显式开启才透传（默认 exact）", async () => {
    mocks.resolveFundNavBatch.mockResolvedValue({
      data: [hit("006717", 1.1761)]
    });

    await navCache.getNavs(["006717"], "2020-05-09", { mode: "at_or_before" });

    expect(mocks.resolveFundNavBatch).toHaveBeenCalledWith(
      ["006717"],
      "2020-05-09",
      "at_or_before"
    );
  });

  it("后端失败 ⇒ 不抛，返回空映射", async () => {
    mocks.resolveFundNavBatch.mockRejectedValue(new Error("boom"));

    await expect(navCache.getNavs(["006717"], "2020-05-09")).resolves.toEqual(
      {}
    );
  });

  it("取不到的代码不进结果（不编价格）", async () => {
    mocks.resolveFundNavBatch.mockResolvedValue({
      data: [hit("006717", 1.1761)]
    });

    const navs = await navCache.getNavs(["006717", "999999"], "2020-05-09");

    expect(Object.keys(navs)).toEqual(["006717"]);
  });

  it("clearCache 清掉该基金所有日期 / 口径的缓存", async () => {
    mocks.resolveFundNavBatch.mockResolvedValue({
      data: [hit("006717", 1.1761)]
    });
    await navCache.getNavs(["006717"], "2020-05-09");
    await navCache.getNavs(["006717"], "2020-05-09", { mode: "at_or_before" });

    navCache.clearCache("006717");

    const remaining = Array.from(store.keys()).filter(key =>
      key.startsWith("nav:")
    );
    expect(remaining).toEqual([]);
  });
});
