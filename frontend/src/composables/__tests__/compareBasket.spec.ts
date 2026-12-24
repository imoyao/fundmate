import { describe, expect, it, vi } from "vitest";

// compareBasket 模块级会创建 useSyncedPreference 单例，其链路引到 userPreference → http → supabase；
// node 环境没有 VITE_SUPABASE_* / window，故与 useSyncedPreference.spec.ts 同款：
// 挂最小 localStorage 假实现 + mock 掉云端读写。
vi.hoisted(() => {
  const ls = new Map<string, string>();
  vi.stubGlobal("window", {
    localStorage: {
      getItem: (k: string) => ls.get(k) ?? null,
      setItem: (k: string, v: string) => {
        ls.set(k, v);
      },
      removeItem: (k: string) => {
        ls.delete(k);
      }
    }
  });
});

vi.mock("@/api/userPreference", () => ({
  getUserPreference: vi.fn(async () => ({ data: null })),
  putUserPreference: vi.fn(async () => ({ data: {} }))
}));

import {
  COMPARE_LIMITS,
  COMPARE_MIN,
  normalizeBasket,
  toggleCompareSymbol,
  type CompareBasketValue
} from "../compareBasket";

const empty: CompareBasketValue = {
  buckets: { fund: [], index: [], manager: [] }
};

describe("compareBasket（#1969）", () => {
  it("去重保序，加入与移出对称", () => {
    const a = toggleCompareSymbol(empty, "fund", "021179");
    expect(a.action).toBe("added");
    const b = toggleCompareSymbol(a.basket, "fund", "017960");
    expect(b.basket.buckets.fund).toEqual(["021179", "017960"]);
    const c = toggleCompareSymbol(b.basket, "fund", "021179");
    expect(c.action).toBe("removed");
    expect(c.basket.buckets.fund).toEqual(["017960"]);
  });

  it("品类分桶互不污染", () => {
    const a = toggleCompareSymbol(empty, "fund", "021179");
    const b = toggleCompareSymbol(a.basket, "index", "000300");
    expect(b.basket.buckets.fund).toEqual(["021179"]);
    expect(b.basket.buckets.index).toEqual(["000300"]);
  });

  it("达上限拒绝且不静默截断", () => {
    let basket = empty;
    for (let i = 0; i < COMPARE_LIMITS.manager; i++) {
      basket = toggleCompareSymbol(basket, "manager", `M${i}`).basket;
    }
    const over = toggleCompareSymbol(basket, "manager", "M_OVER");
    expect(over.action).toBe("limit");
    expect("limit" in over && over.limit).toBe(4);
    expect(over.basket.buckets.manager).toHaveLength(4);
  });

  it("最少 2 个才能对比", () => {
    expect(COMPARE_MIN).toBe(2);
  });

  it("云端值必须是 JSON 对象（{ buckets }），拒绝裸数组", () => {
    expect(normalizeBasket(["021179", "017960"])).toBeNull();
    expect(
      normalizeBasket({ buckets: { fund: ["021179"] } })?.buckets.fund
    ).toEqual(["021179"]);
    expect(normalizeBasket({ buckets: { fund: "021179" } })).toBeNull();
  });

  it("归一化时截断超上限并去重", () => {
    const list = Array.from({ length: 8 }, (_, i) => `F${i}`);
    const normalized = normalizeBasket({ buckets: { fund: [...list, "F0"] } });
    expect(normalized?.buckets.fund).toEqual(
      list.slice(0, COMPARE_LIMITS.fund)
    );
  });
});
