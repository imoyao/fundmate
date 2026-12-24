// frontend/src/layout/components/lay-search/productSearchModel.ts
/**
 * 顶部全局搜索的产品资源映射模型（#4059）。
 *
 * 展示列复用 `components/QuickEntry/assetOptionColumns.ts` 的 `rowColumns` 口径：
 * 组合类标的（基金经理 `MGR_<hash>`、投顾组合 `ZHxxxx` 等）只展示「名称 + 公司/平台·主理人 + 类型」，
 * 绝不把内部编码摆给用户。为避免导航路径上的内部码混进展示行 JSON，
 * `rows`（纯展示字段）与 `paths`（key → 详情页路径）分开返回。
 */
import type { AssetSearchResult } from "@/api/search";
import {
  rowColumns,
  type RowColumns,
  type SearchAssetOption
} from "@/components/QuickEntry/assetOptionColumns";
import { isDetailAssetType, productRoute } from "@/utils/productIdentity";
import type { optionsItem } from "./types";

/** 展示行：key 只是序号，columns 仅含 name / sub / type / typeKey */
export interface ProductSearchRow extends RowColumns {
  key: string;
}

export interface ProductSearchModel {
  rows: ProductSearchRow[];
  /** key → 可跳转详情页路径；品类暂无详情页时为空串 */
  paths: Record<string, string>;
}

/** 把聚合搜索结果转成「展示行 + 路径表」 */
export function buildProductSearchModel(
  results: AssetSearchResult[]
): ProductSearchModel {
  const rows: ProductSearchRow[] = [];
  const paths: Record<string, string> = {};
  results.forEach((item, index) => {
    const key = String(index);
    const option: SearchAssetOption = {
      symbol: item.code,
      name: item.name,
      type: item.asset_type,
      market: item.market,
      venue: item.venue,
      extra: item.extra
    };
    rows.push({ key, ...rowColumns(option) });
    paths[key] = isDetailAssetType(item.asset_type)
      ? productRoute({ assetType: item.asset_type, symbol: item.code })
      : "";
  });
  return { rows, paths };
}

/** 展示行 → 历史/收藏条目（标题只用展示名，path 仅用于跳转） */
export function productHistoryItem(
  row: ProductSearchRow,
  path: string,
  type: "history" | "collect"
): optionsItem {
  return {
    path,
    type,
    meta: {
      title: row.name,
      icon: ""
    }
  };
}
