/**
 * 最近浏览的产品（#1968 对比候选「最近浏览」）。
 *
 * 前端本地记录，不落库、不上云；只保留最近 12 条。容错：坏 JSON / 字段缺失
 * 一律清成空列表，不让历史脏数据把详情页弄崩。
 */
export interface RecentProduct {
  symbol: string;
  assetType: string;
  name: string;
  visitedAt: number;
}

const STORAGE_KEY = "fm-recent-products-v1";
const MAX_ITEMS = 12;

function isRecentProduct(value: unknown): value is RecentProduct {
  if (!value || typeof value !== "object") return false;
  const row = value as Record<string, unknown>;
  return (
    typeof row.symbol === "string" &&
    row.symbol.length > 0 &&
    typeof row.assetType === "string" &&
    typeof row.name === "string" &&
    typeof row.visitedAt === "number"
  );
}

export function parseRecentProducts(raw: string | null): RecentProduct[] {
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const seen = new Set<string>();
    const out: RecentProduct[] = [];
    for (const item of parsed) {
      if (!isRecentProduct(item)) continue;
      const key = `${item.assetType}:${item.symbol}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(item);
      if (out.length >= MAX_ITEMS) break;
    }
    return out;
  } catch {
    return [];
  }
}

function resolveStorage(storage?: Storage | null): Storage | null {
  if (storage !== undefined) return storage;
  try {
    return typeof localStorage !== "undefined" ? localStorage : null;
  } catch {
    return null;
  }
}

export function readRecentProducts(storage?: Storage | null): RecentProduct[] {
  const store = resolveStorage(storage);
  if (!store) return [];
  try {
    return parseRecentProducts(store.getItem(STORAGE_KEY));
  } catch {
    return [];
  }
}

export function recordRecentProduct(
  item: Omit<RecentProduct, "visitedAt"> & { visitedAt?: number },
  storage?: Storage | null,
  now = Date.now()
): RecentProduct[] {
  if (!item.symbol) return readRecentProducts(storage);
  const store = resolveStorage(storage);
  const next: RecentProduct = {
    symbol: item.symbol,
    assetType: item.assetType || "fund",
    name: item.name || item.symbol,
    visitedAt: item.visitedAt ?? now
  };
  const existing = readRecentProducts(store).filter(
    row =>
      !(
        row.symbol === next.symbol &&
        row.assetType.toLowerCase() === next.assetType.toLowerCase()
      )
  );
  const list = [next, ...existing].slice(0, MAX_ITEMS);
  try {
    store?.setItem(STORAGE_KEY, JSON.stringify(list));
  } catch {
    // 隐私模式 / 配额满：最近浏览是锦上添花，写失败不影响页面
  }
  return list;
}
