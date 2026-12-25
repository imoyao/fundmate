import { describe, expect, it } from "vitest";
import {
  dedupeCandidates,
  hotFundCandidates,
  recentFundCandidates,
  similarFundCandidates,
  watchlistFundCandidates
} from "../compareCandidatesModel";

function memoryStorage(): Storage {
  const bucket = new Map<string, string>();
  return {
    get length() {
      return bucket.size;
    },
    clear: () => bucket.clear(),
    getItem: key => bucket.get(key) ?? null,
    key: index => Array.from(bucket.keys())[index] ?? null,
    removeItem: key => {
      bucket.delete(key);
    },
    setItem: (key, value) => {
      bucket.set(key, value);
    }
  };
}

describe("dedupeCandidates：排除当前基金并去重保序", () => {
  it("当前基金与重复项被剔除，顺序按输入保留", () => {
    const out = dedupeCandidates(
      [
        { symbol: "005827", name: "当前" },
        { symbol: "161725", name: "招商中证白酒" },
        { symbol: "161725", name: "重复" },
        { symbol: "110022", name: "易方达消费" }
      ],
      "005827"
    );
    expect(out.map(item => item.symbol)).toEqual(["161725", "110022"]);
  });

  it("大小写与空白归一后去重", () => {
    const out = dedupeCandidates(
      [
        { symbol: "SH600519", name: "A" },
        { symbol: " sh600519 ", name: "B" }
      ],
      "000001"
    );
    expect(out).toHaveLength(1);
  });
});

describe("各来源的候选映射", () => {
  it("自选只取基金品类", () => {
    const out = watchlistFundCandidates([
      {
        symbol: "005827",
        asset_type: "fund",
        display_name: "易方达蓝筹"
      } as never,
      {
        symbol: "SH600519",
        asset_type: "stock",
        display_name: "贵州茅台"
      } as never
    ]);
    expect(out).toEqual([{ symbol: "005827", name: "易方达蓝筹" }]);
  });

  it("最近浏览只取基金且保留名称", () => {
    const out = recentFundCandidates([
      {
        symbol: "005827",
        assetType: "fund",
        name: "易方达蓝筹",
        visitedAt: 1
      },
      {
        symbol: "SH600519",
        assetType: "stock",
        name: "贵州茅台",
        visitedAt: 2
      }
    ]);
    expect(out).toEqual([{ symbol: "005827", name: "易方达蓝筹" }]);
  });

  it("相似基金 degraded 时不产出候选", () => {
    expect(
      similarFundCandidates({ degraded: true, items: [] } as never)
    ).toEqual([]);
    expect(
      similarFundCandidates({
        degraded: false,
        items: [{ fund_code: "161725", fund_name: "白酒" }]
      } as never)
    ).toEqual([{ symbol: "161725", name: "白酒" }]);
  });

  it("热门取首个有数据的偏好榜", () => {
    const out = hotFundCandidates({
      as_of: "2026-12-24",
      stale: false,
      boards: [
        { key: "other", title: "其他", description: "", funds: [] },
        {
          key: "excess",
          title: "稳健超额",
          description: "",
          funds: [
            { fund_code: "005827", fund_name: "易方达蓝筹" },
            { fund_code: "161725", fund_name: "招商中证白酒" }
          ]
        }
      ]
    });
    expect(out).toEqual([
      { symbol: "005827", name: "易方达蓝筹" },
      { symbol: "161725", name: "招商中证白酒" }
    ]);
  });
});

describe("最近浏览记录：读写与去重", () => {
  it("新记录置顶、同标的去重、最多 12 条", async () => {
    const { recordRecentProduct, readRecentProducts } = await import(
      "../recentProducts"
    );
    const store = memoryStorage();
    for (let i = 0; i < 15; i += 1) {
      recordRecentProduct(
        { symbol: `00000${i}`, assetType: "fund", name: `基金${i}` },
        store,
        i
      );
    }
    const list = readRecentProducts(store);
    expect(list).toHaveLength(12);
    expect(list[0].symbol).toBe("0000014");

    recordRecentProduct(
      { symbol: "0000010", assetType: "fund", name: "更新后的名字" },
      store,
      99
    );
    const again = readRecentProducts(store);
    expect(again[0]).toMatchObject({
      symbol: "0000010",
      name: "更新后的名字"
    });
    expect(again.filter(row => row.symbol === "0000010")).toHaveLength(1);
  });

  it("坏 JSON 不抛出，按空列表处理", async () => {
    const { parseRecentProducts } = await import("../recentProducts");
    expect(parseRecentProducts("{bad json")).toEqual([]);
  });
});
