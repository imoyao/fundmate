// frontend/src/layout/components/lay-search/__tests__/productSearchModel.spec.ts
// #4059（含二轮体验收口）：顶部全局搜索的产品资源映射、编码展示与资产历史契约。
import { describe, expect, it } from "vitest";
import type { AssetSearchResult } from "@/api/search";
import {
  assetHistoryToRow,
  buildAssetHistoryEntry,
  buildProductSearchModel,
  isAssetHistoryEntry,
  targetToWatchAsset,
  upsertAssetHistory,
  upsertMenuHistory,
  watchSymbolKey
} from "../productSearchModel";

const RESULTS: AssetSearchResult[] = [
  {
    code: "SH600519",
    name: "贵州茅台",
    asset_type: "stock",
    market: "CN_A",
    venue: "EXCHANGE"
  },
  {
    code: "004369",
    name: "某基金",
    asset_type: "fund",
    market: "CN_A",
    venue: "OTC"
  },
  {
    code: "510300",
    name: "沪深300ETF",
    asset_type: "etf",
    market: "CN_A",
    venue: "EXCHANGE"
  },
  {
    code: "113050",
    name: "某可转债",
    asset_type: "bond",
    market: "CN_A",
    venue: "EXCHANGE"
  },
  {
    code: "000300",
    name: "沪深300",
    asset_type: "index",
    market: "CSI",
    venue: ""
  },
  {
    code: "MGR_98ce0328fff1",
    name: "梁辰",
    asset_type: "manager",
    market: "",
    venue: "",
    extra: { company: "易方达基金" }
  },
  {
    code: "ZH012926",
    name: "远足",
    asset_type: "portfolio",
    market: "",
    venue: "",
    extra: { platform: "QIEMAN", host: "主理人" }
  },
  {
    code: "BC000001",
    name: "某银行理财",
    asset_type: "bank_wealth",
    market: "",
    venue: "OTC"
  },
  {
    code: "BTC",
    name: "比特币",
    asset_type: "crypto",
    market: "",
    venue: ""
  }
];

describe("buildProductSearchModel（#4059 二轮）", () => {
  it("只保留能直达详情页的品类，且每一行都有非空详情页路径（不存在搜到跳不过的行列）", () => {
    const model = buildProductSearchModel(RESULTS);
    expect(model.rows).toHaveLength(7);
    for (const row of model.rows) {
      expect(model.targets[row.key]?.path).toBeTruthy();
      expect(model.targets[row.key].path).toMatch(
        /^\/(stock|fund|etf|bond|index|manager|portfolio)\//
      );
    }
    const allKeys = Object.keys(model.targets);
    expect(allKeys).toHaveLength(7);
    expect(JSON.stringify(model.rows)).not.toContain("某银行理财");
    expect(JSON.stringify(model.rows)).not.toContain("比特币");
  });

  it("编码展示：除基金经理外所有品类（含投顾组合）都显示编码，经理显所属公司且不泄露 MGR_ 码", () => {
    const model = buildProductSearchModel(RESULTS);
    expect(model.rows[0]).toMatchObject({
      name: "贵州茅台",
      sub: "SH600519",
      type: "股票",
      typeKey: "stock"
    });
    expect(model.rows[1].sub).toBe("004369");
    expect(model.rows[3].sub).toBe("113050");
    expect(model.rows[4].sub).toBe("000300");
    // 用户明确：除基金经理外其它编码也要显示出来
    expect(model.rows[6]).toMatchObject({ sub: "ZH012926", type: "投顾组合" });

    expect(model.rows[5]).toMatchObject({
      name: "梁辰",
      sub: "易方达基金",
      type: "基金经理",
      typeKey: "manager"
    });
    expect(JSON.stringify(model.rows)).not.toContain("MGR_98ce0328fff1");
    expect(model.targets[model.rows[5].key].path).toBe(
      "/manager/MGR_98ce0328fff1"
    );
  });

  it("空结果不抛错", () => {
    expect(buildProductSearchModel([])).toEqual({ rows: [], targets: {} });
  });
});

describe("资产搜索历史模型（类型 + 编码入历史）", () => {
  it("历史条目保存编码/公司、类型标签与路径，转回展示行后字段完整", () => {
    const model = buildProductSearchModel(RESULTS);
    const fundEntry = buildAssetHistoryEntry(
      model.rows[1],
      model.targets[model.rows[1].key]
    );
    const fundRow = assetHistoryToRow(fundEntry);
    expect(fundRow).toMatchObject({
      name: "某基金",
      sub: "004369",
      type: "基金",
      typeKey: "fund"
    });
    expect(fundEntry.path).toBe("/fund/004369");

    const mgrEntry = buildAssetHistoryEntry(
      model.rows[5],
      model.targets[model.rows[5].key]
    );
    const mgrRow = assetHistoryToRow(mgrEntry);
    expect(mgrRow.sub).toBe("易方达基金");
    // 展示字段（名称/副标题/类型）不含 MGR_ 码；key 只是内部路由标识不渲染
    expect(`${mgrRow.name}|${mgrRow.sub}|${mgrRow.type}`).not.toContain("MGR_");
  });

  it("结构校验淘汰旧版只有 meta.title 的历史记录", () => {
    const legacy = {
      path: "/fund/004369",
      type: "history",
      meta: { title: "某基金" }
    };
    expect(isAssetHistoryEntry(legacy)).toBe(false);
    expect(
      isAssetHistoryEntry({
        path: "/fund/004369",
        symbol: "004369",
        assetType: "fund",
        market: "CN_A",
        venue: "OTC",
        name: "某基金",
        sub: "004369",
        typeLabel: "基金"
      })
    ).toBe(true);
  });

  it("写入历史按 path 去重置顶并受容量上限约束，不修改原数组", () => {
    const model = buildProductSearchModel(RESULTS);
    const e1 = buildAssetHistoryEntry(
      model.rows[0],
      model.targets[model.rows[0].key]
    );
    const e2 = buildAssetHistoryEntry(
      model.rows[1],
      model.targets[model.rows[1].key]
    );
    const base = upsertAssetHistory([], e1, 5);
    const next = upsertAssetHistory(base, e2, 5);
    const bumped = upsertAssetHistory(next, e1, 5);
    expect(base.map(i => i.path)).toEqual(["/stock/SH600519"]);
    expect(next.map(i => i.path)).toEqual(["/fund/004369", "/stock/SH600519"]);
    expect(bumped.map(i => i.path)).toEqual([
      "/stock/SH600519",
      "/fund/004369"
    ]);
    expect(upsertAssetHistory(next, e2, 1)).toHaveLength(1);
  });

  it("菜单历史按 path 去重置顶", () => {
    const list = upsertMenuHistory([], "/a", { title: "A" }, 10);
    const next = upsertMenuHistory(list, "/b", { title: "B" }, 10);
    const bumped = upsertMenuHistory(next, "/a", { title: "A" }, 10);
    expect(bumped.map(i => i.path)).toEqual(["/a", "/b"]);
  });
});

describe("自选匹配与预填入参", () => {
  it("watchSymbolKey：经理 MGR_ 哈希大小写归一，股票编码原样精确匹配", () => {
    expect(watchSymbolKey("MGR_ABCdef", "manager")).toBe(
      watchSymbolKey("mgr_abcdef", "manager")
    );
    expect(watchSymbolKey("SH600519", "stock")).toBe("SH600519");
  });

  it("targetToWatchAsset 透传 symbol / type / market / venue / extra", () => {
    const model = buildProductSearchModel(RESULTS);
    const t = model.targets[model.rows[1].key];
    expect(targetToWatchAsset(t)).toMatchObject({
      symbol: "004369",
      name: "某基金",
      market: "CN_A",
      type: "fund",
      venue: "OTC"
    });
  });
});
