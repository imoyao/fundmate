import {
  fetchIndexReturns,
  getBondProfile,
  getFundPerformance,
  getFundProfile,
  getStockProfile,
  type BondProfileResult,
  type FundPerformanceResult,
  type FundProfileResult,
  type IndexReturnsResult,
  type StockProfileResult
} from "@/api/products";

/**
 * 详情页三条档案端点的**页内单次取数**（缓存 + in-flight 去重）。
 *
 * ## 为什么需要（#1734）
 *
 * 首屏加了「第一数字」锚点（`heroSection/ProductHeroQuote.vue`）：基金页要
 * `fund-profile`、股票/ETF 页要 `stock-profile`、指数页要 `index-returns`。
 * 而下方区块（基金资料 / 股票行情 / 阶段性收益）**本来就要取同一份**——
 * 各自取数就是同一次浏览对同一端点发两次请求（同 advisorProfileCache 的由来）。
 *
 * ## 边界
 *
 * - 只缓存**公开档案**（净值 / 点位 / 行业涨跌），一次浏览期间不会变；
 * - 失败**不缓存**（一次网络抖动不该让「稍后再看」也看不到）；
 * - 没有 TTL：缓存随页面模块存活，刷新页面即清空。
 * - 键带 `market`（stock-profile 的市场消歧参数），不合并不同市场的结果。
 */

export interface MemoCache<T> {
  fetch(key: string): Promise<T>;
  /** 绕过缓存的静默重拉（#4313「准备中」局部轮询用）：结果照常写回缓存，并发共用在途请求 */
  refresh(key: string): Promise<T>;
  /** 仅测试用：清空缓存，避免用例之间互相污染 */
  reset(): void;
}

/** 通用 memo：命中缓存直接返回；并发调用共用同一个在途请求；失败不写入 */
export function memoCache<T>(load: (key: string) => Promise<T>): MemoCache<T> {
  const cache = new Map<string, T>();
  const inflight = new Map<string, Promise<T>>();
  return {
    fetch(key: string) {
      const hit = cache.get(key);
      if (hit !== undefined) return Promise.resolve(hit);
      const running = inflight.get(key);
      if (running) return running;
      const request = load(key)
        .then(value => {
          cache.set(key, value);
          return value;
        })
        .finally(() => {
          inflight.delete(key);
        });
      inflight.set(key, request);
      return request;
    },
    refresh(key: string) {
      const running = inflight.get(key);
      if (running) return running;
      const request = load(key)
        .then(value => {
          cache.set(key, value);
          return value;
        })
        .finally(() => {
          inflight.delete(key);
        });
      inflight.set(key, request);
      return request;
    },
    reset() {
      cache.clear();
      inflight.clear();
    }
  };
}

const fundProfile = memoCache<FundProfileResult>(async code => {
  const res = await getFundProfile(code);
  return res.data;
});

const stockProfile = memoCache<StockProfileResult>(async key => {
  const [symbol, market] = key.split("|");
  const res = await getStockProfile({ symbol, market: market || undefined });
  return res.data;
});

const indexReturns = memoCache<IndexReturnsResult>(async symbol => {
  const res = await fetchIndexReturns(symbol);
  return res.data;
});

const bondProfile = memoCache<BondProfileResult>(async symbol => {
  const res = await getBondProfile(symbol);
  return res.data;
});

const fundPerformance = memoCache<FundPerformanceResult>(async code => {
  const res = await getFundPerformance(code);
  return res.data;
});

/** 基金资料（`fund-profile` 端点）：hero 锚点与基金资料区块共用一次请求 */
export function fetchFundProfile(code: string): Promise<FundProfileResult> {
  return fundProfile.fetch(code);
}

/** 基金资料静默重拉（#4313「准备中」局部轮询）：绕过缓存，结果写回供后续命中 */
export function fetchFundProfileFresh(
  code: string
): Promise<FundProfileResult> {
  return fundProfile.refresh(code);
}

/** 股票 / ETF 行情档案（`stock-profile` 端点）：hero 锚点与行情区块共用一次请求 */
export function fetchStockProfile(
  symbol: string,
  market?: string
): Promise<StockProfileResult> {
  return stockProfile.fetch(`${symbol}|${market ?? ""}`);
}

/** 指数区间收益 + 最新点位（`index-returns` 端点）：hero 锚点与阶段性收益块共用一次请求 */
export function fetchIndexReturnsCached(
  symbol: string
): Promise<IndexReturnsResult> {
  return indexReturns.fetch(symbol);
}

/** 可转债资料（`bond-profile` 端点）：条款与强赎卡 + 下修历史表共用一次请求（#1875） */
export function fetchBondProfile(symbol: string): Promise<BondProfileResult> {
  return bondProfile.fetch(symbol);
}

/** 基金业绩与风险（`fund-performance` 端点）：业绩卡与五维诊断共用一次请求 */
export function fetchFundPerformance(
  code: string
): Promise<FundPerformanceResult> {
  return fundPerformance.fetch(code);
}

/** 基金业绩与风险静默重拉（#4313「准备中」局部轮询）：绕过缓存 */
export function fetchFundPerformanceFresh(
  code: string
): Promise<FundPerformanceResult> {
  return fundPerformance.refresh(code);
}

/** 仅测试用：清空全部缓存 */
export function resetProductProfileCaches() {
  fundProfile.reset();
  stockProfile.reset();
  indexReturns.reset();
  bondProfile.reset();
  fundPerformance.reset();
}
