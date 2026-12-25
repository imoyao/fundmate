// frontend/src/layout/components/lay-search/__tests__/productSearchModel.spec.ts
// #4059：顶部全局搜索的产品资源映射契约。
import { describe, expect, it } from "vitest";
import type { AssetSearchResult } from "@/api/search";
import {
  buildProductSearchModel,
  productHistoryItem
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
    code: "113050",
    name: "某可转债",
    asset_type: "bond",
    market: "CN_A",
    venue: "EXCHANGE"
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
    extra: { platform: "qieman", host: "主理人" }
  }
];

describe("buildProductSearchModel（#4059）", () => {
  it("股票/基金/可转债/经理都有展示行和详情页路径", () => {
    const model = buildProductSearchModel(RESULTS);
    expect(model.rows).toHaveLength(5);
    expect(model.rows[0]).toMatchObject({
      name: "贵州茅台",
      sub: "SH600519",
      typeKey: "stock"
    });
    expect(model.paths["0"]).toBe("/stock/SH600519");
    expect(model.paths["1"]).toBe("/fund/004369");
    expect(model.paths["2"]).toBe("/bond/113050");
    expect(model.paths["3"]).toBe("/manager/MGR_98ce0328fff1");
    expect(model.paths["4"]).toBe("/portfolio/ZH012926");
  });

  it("组合类展示行复用 assetOptionColumns 口径，绝不出现内部码", () => {
    const model = buildProductSearchModel(RESULTS);
    const rowsJson = JSON.stringify(model.rows);
    expect(rowsJson).not.toContain("MGR_98ce0328fff1");
    expect(rowsJson).not.toContain("ZH012926");
    expect(model.rows[3]).toMatchObject({
      name: "梁辰",
      sub: "易方达基金",
      typeKey: "manager"
    });
    expect(model.rows[4].sub).toContain("主理人");
    expect(model.rows[4].sub).not.toContain("ZH012926");
  });

  it("历史/收藏标题只用展示名，不把内部码摆给用户", () => {
    const model = buildProductSearchModel(RESULTS);
    const item = productHistoryItem(model.rows[3], model.paths["3"], "history");
    expect(item.meta.title).toBe("梁辰");
    expect(item.path).toBe("/manager/MGR_98ce0328fff1");
    expect(item.type).toBe("history");
  });

  it("暂无详情页的品类给出空路径，空结果不抛错", () => {
    const model = buildProductSearchModel([
      {
        code: "UNKNOWN",
        name: "未知品类",
        asset_type: "other",
        market: "",
        venue: ""
      }
    ]);
    expect(model.rows).toHaveLength(1);
    expect(model.paths["0"]).toBe("");
    expect(buildProductSearchModel([])).toEqual({ rows: [], paths: {} });
  });
});
