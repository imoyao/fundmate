// frontend/src/layout/components/lay-search/productSearchModel.ts
/**
 * 顶部全局搜索的产品资源映射与历史模型（#4059 二轮体验收口）。
 *
 * 口径（owner 反馈定稿）：
 * - **只保留能直达独立详情页的品类**（`DETAIL_ASSET_TYPES`）：搜得到就必须点得开、跳得过去，
 *   不再返回「无详情页、点击被禁用」的死行；且去掉原先按当前高亮行计算的全列表 `navigable` 连坐。
 * - **编码展示**：除「基金经理」不展示 `MGR_<hash>` 派生码（改显所属公司）外，其余品类
 *   （股票 / 基金 / ETF / 可转债 / 指数 / 投顾组合等）一律显示编码。
 * - **行结构与配色**复用 `assetOptionColumns` 的类型标签 / 品类 pill 色（`--asset-cat-*`），
 *   纯展示字段 `rows` 与跳转/自选用的 `targets` 分离。
 */
import type { AssetSearchResult, AssetSearchExtra } from "@/api/search";
import { typeLabelOf } from "@/components/QuickEntry/assetOptionColumns";
import type { SearchAssetOption } from "@/components/QuickEntry/assetOptionColumns";
import { managerSymbol, productRoute } from "@/utils/productIdentity";
import { getTypeLabel } from "@/constants/assetType";
import type { optionsItem } from "./types";

/** 展示行：纯 UI 字段，不携带经理的 MGR_ 内部码 */
export interface ProductSearchRow {
  key: string;
  /** 主视觉：资产名称 */
  name: string;
  /** 次要锚点：编码（除经理外）或所属公司（经理） */
  sub?: string;
  /** 类型中文标签（类型胶囊文本） */
  type: string;
  /** 原始 asset_type（胶囊配色 key） */
  typeKey: string;
}

/** 行对应的跳转 / 加自选目标（含真实 symbol 与详情页路径，path 必非空） */
export interface ProductSearchTarget {
  symbol: string;
  name: string;
  assetType: string;
  market: string;
  venue: string;
  path: string;
  extra?: AssetSearchExtra;
}

export interface ProductSearchModel {
  rows: ProductSearchRow[];
  /** key → 详情页跳转与自选目标 */
  targets: Record<string, ProductSearchTarget>;
}

/** 本地持久化的资产搜索历史条目（含编码/类型展示所需的全部字段） */
export interface AssetHistoryEntry {
  path: string;
  symbol: string;
  assetType: string;
  market: string;
  venue: string;
  name: string;
  sub?: string;
  typeLabel: string;
}

/** 聚合搜索结果 → 「可跳转展示行 + 目标表」；无详情页品类直接不进入列表 */
export function buildProductSearchModel(
  results: AssetSearchResult[]
): ProductSearchModel {
  const rows: ProductSearchRow[] = [];
  const targets: Record<string, ProductSearchTarget> = {};
  results.forEach(item => {
    const option: SearchAssetOption = {
      symbol: item.code,
      name: item.name,
      type: item.asset_type,
      market: item.market ?? "",
      venue: item.venue ?? "",
      extra: item.extra
    };
    const path = isNavigableAsset(item.asset_type, item.code);
    if (!path) return;

    const key = String(rows.length);
    const isManager = item.asset_type === "manager";
    rows.push({
      key,
      name: item.name,
      // 基金经理只显所属公司（不露 MGR_ 哈希码）；其它品类一律显编码
      sub: isManager
        ? item.extra?.company || undefined
        : item.code || undefined,
      type: typeLabelOf(option),
      typeKey: item.asset_type
    });
    targets[key] = {
      symbol: item.code,
      name: item.name,
      assetType: item.asset_type,
      market: item.market ?? "",
      venue: item.venue ?? "",
      path,
      extra: item.extra
    };
  });
  return { rows, targets };
}

function isNavigableAsset(assetType: string, code: string): string {
  if (!code || !assetType) return "";
  return productRoute({ assetType, symbol: code });
}

/** 展示行 + 目标 → 资产历史持久化条目 */
export function buildAssetHistoryEntry(
  row: ProductSearchRow,
  target: ProductSearchTarget
): AssetHistoryEntry {
  return {
    path: target.path,
    symbol: target.symbol,
    assetType: target.assetType,
    market: target.market,
    venue: target.venue,
    name: row.name,
    sub: row.sub,
    typeLabel: row.type
  };
}

/** 资产历史条目 → 展示行（key 用 path，天然唯一） */
export function assetHistoryToRow(entry: AssetHistoryEntry): ProductSearchRow {
  return {
    key: entry.path,
    name: entry.name,
    sub:
      entry.sub || (entry.assetType === "manager" ? undefined : entry.symbol),
    type: entry.typeLabel || getTypeLabel(entry.assetType),
    typeKey: entry.assetType
  };
}

/** 校验本地读出的历史记录结构（旧版只有 meta.title 的条目会被判 false 自动淘汰） */
export function isAssetHistoryEntry(v: unknown): v is AssetHistoryEntry {
  if (!v || typeof v !== "object") return false;
  const o = v as Record<string, unknown>;
  return (
    typeof o.path === "string" &&
    o.path.length > 0 &&
    typeof o.name === "string" &&
    o.name.length > 0 &&
    typeof o.assetType === "string" &&
    o.assetType.length > 0 &&
    typeof o.symbol === "string" &&
    typeof o.market === "string" &&
    typeof o.venue === "string" &&
    typeof o.typeLabel === "string"
  );
}

/** 自选匹配键：经理哈希码大小写不敏感，其余按原始 symbol 精确匹配 */
export function watchSymbolKey(symbol: string, assetType?: string): string {
  if (assetType === "manager") return managerSymbol(symbol).toUpperCase();
  return (symbol || "").trim();
}

/** 写入资产历史（同 path 去重并置顶，超容量淘汰末尾，返回新数组不改入参） */
export function upsertAssetHistory(
  list: AssetHistoryEntry[],
  entry: AssetHistoryEntry,
  max: number
): AssetHistoryEntry[] {
  const rest = list.filter(item => item.path !== entry.path);
  return [entry, ...rest].slice(0, Math.max(1, max));
}

/** 写入菜单历史（同 path 去重并置顶，超容量淘汰末尾） */
export function upsertMenuHistory(
  list: optionsItem[],
  path: string,
  meta: { title?: string; icon?: string },
  max: number
): optionsItem[] {
  const rest = list.filter(item => item.path !== path);
  const nextItem: optionsItem = { path, type: "history", meta };
  return [nextItem, ...rest].slice(0, Math.max(1, max));
}

/** 跳转 / 加自选目标 → AddToWatchlistModal 预填资产结构 */
export function targetToWatchAsset(
  target: ProductSearchTarget
): SearchAssetOption {
  return {
    symbol: target.symbol,
    name: target.name,
    market: target.market,
    type: target.assetType,
    venue: target.venue,
    extra: target.extra
  };
}
