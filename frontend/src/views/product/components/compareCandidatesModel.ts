import type { FundPoolData, FundPoolRow } from "@/api/fundPool";
import type { SimilarFundsResult } from "@/api/funds";
import type { WatchlistItem } from "@/api/types";
import type { RecentProduct } from "./recentProducts";

/**
 * 基金对比的预判候选（#1968）：自选 / 最近浏览 / 同赛道 / 热门。
 *
 * 只做候选收集与去重，不排序、不打分；同一只基金在多个来源出现时只留一份，
 * 且永远排除当前基金自己。
 */
export type CompareCandidateCategory =
  | "watchlist"
  | "recent"
  | "similar"
  | "hot";

export interface CompareCandidate {
  symbol: string;
  name: string;
}

export const COMPARE_CANDIDATE_TABS: readonly {
  label: string;
  value: CompareCandidateCategory;
}[] = [
  { label: "自选", value: "watchlist" },
  { label: "最近浏览", value: "recent" },
  { label: "同赛道", value: "similar" },
  { label: "热门", value: "hot" }
];

const MAX_CANDIDATES = 8;

function normalizeSymbol(symbol: string): string {
  return symbol.trim().toLowerCase();
}

export function dedupeCandidates(
  raw: CompareCandidate[],
  currentSymbol: string,
  limit = MAX_CANDIDATES
): CompareCandidate[] {
  const current = normalizeSymbol(currentSymbol);
  const seen = new Set<string>([current]);
  const out: CompareCandidate[] = [];
  for (const item of raw) {
    const symbol = item.symbol.trim();
    const key = normalizeSymbol(symbol);
    if (!symbol || seen.has(key)) continue;
    seen.add(key);
    out.push({ symbol, name: item.name.trim() || symbol });
    if (out.length >= limit) break;
  }
  return out;
}

export function watchlistFundCandidates(
  items: WatchlistItem[]
): CompareCandidate[] {
  return items
    .filter(item => (item.asset_type || "").toLowerCase() === "fund")
    .map(item => ({
      symbol: item.symbol,
      name: item.display_name || item.symbol
    }));
}

export function recentFundCandidates(
  items: RecentProduct[]
): CompareCandidate[] {
  return items
    .filter(item => item.assetType.toLowerCase() === "fund")
    .map(item => ({ symbol: item.symbol, name: item.name || item.symbol }));
}

export function similarFundCandidates(
  result: SimilarFundsResult | null | undefined
): CompareCandidate[] {
  if (!result || result.degraded) return [];
  return (result.items ?? []).map(item => ({
    symbol: item.fund_code,
    name: item.fund_name || item.fund_code
  }));
}

const PREFERRED_BOARD_KEYS = [
  "langya",
  "excess",
  "upi",
  "rolling_upi",
  "stepwise_rising",
  "newhigh"
];

function rowToCandidate(row: FundPoolRow): CompareCandidate | null {
  const symbol = typeof row.fund_code === "string" ? row.fund_code.trim() : "";
  if (!symbol) return null;
  const name =
    typeof row.fund_name === "string" && row.fund_name.trim()
      ? row.fund_name.trim()
      : symbol;
  return { symbol, name };
}

export function hotFundCandidates(
  data: FundPoolData | null | undefined
): CompareCandidate[] {
  if (!data?.boards?.length) return [];
  const picked =
    PREFERRED_BOARD_KEYS.map(key =>
      data.boards.find(board => board.key === key)
    ).find((board): board is NonNullable<typeof board> =>
      Boolean(board && board.funds?.length)
    ) ?? data.boards.find(board => board.funds?.length);
  if (!picked) return [];
  return picked.funds
    .map(rowToCandidate)
    .filter((row): row is CompareCandidate => row !== null);
}
