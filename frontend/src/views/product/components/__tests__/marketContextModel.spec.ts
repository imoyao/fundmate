import { describe, expect, it } from "vitest";
import type { IndustryProfile } from "@/api/products";
import {
  buildCrowdingIndex,
  buildMarketContextRows,
  pickCrowding,
  type CrowdingItemLike
} from "../marketContextModel";

function profile(industries: IndustryProfile["industries"]): IndustryProfile {
  return {
    symbol: "000300",
    asset_type: "index",
    scheme: "sw1",
    basis: "index_constituents",
    industries,
    primary: industries[0] ?? null,
    coverage: { mapped: 3, total: 4 },
    effective_date: null,
    note: "按指数成分股的申万一级归属统计"
  };
}

const industry = (code: string, name: string, share = 100) => ({
  industry_code: code,
  industry_name: name,
  constituent_count: 1,
  share_pct: share
});

const item = (code: string, data: unknown): CrowdingItemLike => ({
  item_code: code,
  item_name: "占位名",
  data
});

describe("pickCrowding：分位口径的诚实降级", () => {
  it("综合拥挤度优先", () => {
    expect(
      pickCrowding(item("801780", { crowding_pct: 72.5, amount_pct_rank: 40 }))
    ).toEqual({
      value: 72.5,
      basis: "综合拥挤度"
    });
  });

  it("综合拥挤度为 null 时降级成交额占比分位，并标明口径", () => {
    expect(
      pickCrowding(
        item("801780", { crowding_pct: null, amount_pct_rank: 63.2 })
      )
    ).toEqual({
      value: 63.2,
      basis: "成交额占比分位"
    });
  });

  it("两者都缺 → null，不显示 0", () => {
    expect(
      pickCrowding(
        item("801780", { crowding_pct: null, amount_pct_rank: null })
      )
    ).toEqual({
      value: null,
      basis: "拥挤度"
    });
  });

  it("data 形状异常也安全降级", () => {
    expect(pickCrowding({ item_code: "801780", data: "bad" })).toEqual({
      value: null,
      basis: "拥挤度"
    });
  });
});

describe("buildCrowdingIndex：持仓表按申万代码查拥挤度", () => {
  it("按 item_code 建索引，口径与配色一起带出", () => {
    const idx = buildCrowdingIndex([
      item("801780", { crowding_pct: 72.5, amount_pct_rank: 40 }),
      item("801120", { crowding_pct: null, amount_pct_rank: 63.2 })
    ]);
    expect(idx.get("801780")).toEqual({
      pct: 72.5,
      basis: "综合拥挤度",
      colorClass: "val-high",
      stale: false
    });
    expect(idx.get("801120")?.pct).toBe(63.2);
    expect(idx.get("801120")?.basis).toBe("成交额占比分位");
  });

  it("缺 code 的条目不进索引；无分位时 pct 为 null", () => {
    const idx = buildCrowdingIndex([
      { item_code: "", data: { crowding_pct: 10 } },
      item("801780", { crowding_pct: null, amount_pct_rank: null })
    ]);
    expect(idx.size).toBe(1);
    expect(idx.get("801780")?.pct).toBeNull();
  });
});

describe("buildMarketContextRows：按申万代码精确对齐", () => {
  it("item_code === industry_code 才命中", () => {
    const rows = buildMarketContextRows(
      profile([
        industry("801780", "银行", 60),
        industry("801120", "食品饮料", 40)
      ]),
      [
        item("801780", { crowding_pct: 81 }),
        item("801120", { crowding_pct: 22 })
      ]
    );
    expect(rows.map(r => [r.industry_code, r.crowding_pct])).toEqual([
      ["801780", 81],
      ["801120", 22]
    ]);
  });

  it("同名不同码不会误匹配（禁止中文模糊对齐）", () => {
    // 拥挤度里「银行」挂在另一个代码上，本卡不应把它认作自己行业的分位
    const rows = buildMarketContextRows(profile([industry("801780", "银行")]), [
      { item_code: "999999", item_name: "银行", data: { crowding_pct: 99 } }
    ]);
    expect(rows[0].crowding_pct).toBeNull();
  });

  it("没匹配到拥挤度时保留行业行，数值为 null", () => {
    const rows = buildMarketContextRows(
      profile([industry("801780", "银行", 100)]),
      []
    );
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({
      industry_name: "银行",
      share_pct: 100,
      crowding_pct: null
    });
  });

  it("行业背景为空（data: null）→ 空行数组", () => {
    expect(
      buildMarketContextRows(null, [item("801780", { crowding_pct: 81 })])
    ).toEqual([]);
  });
});
