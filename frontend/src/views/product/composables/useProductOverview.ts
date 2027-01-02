/**
 * 详情页首屏概览卡的数据接线（2027-01 首屏重构）。
 *
 * 一个品类只打**一个主端点**（与概览卡同源、与下方区块共用 `productProfileCache`
 * 的页内缓存，不新增请求）：
 * - 基金：`fund-profile`（净值 / 档案）+ `fund-performance`（阶段收益 / 诊断结论）；
 * - 股票 / ETF：`stock-profile`；
 * - 指数：`index-returns`。
 *
 * #4313「准备中」：冷基金首访 `fund-profile` 带 `nav_pending` → 概览卡指标带先骨架、
 * 之后每 4s 绕过缓存静默重拉（`fetchFundProfileFresh`），出数即替换；
 * 旧后端无该字段 → `sync(false)` 全程空转零请求。
 *
 * 竞态：快速切标的时只认最后一次请求（`seq`），失败不缓存、不污染后续标的。
 */
import { ref, watch } from "vue";
import type {
  FundPerformanceResult,
  FundProfileResult,
  IndexReturnsResult,
  ProductResolveResult,
  StockProfileResult
} from "@/api/products";
import {
  fetchFundPerformance,
  fetchFundProfile,
  fetchFundProfileFresh,
  fetchIndexReturnsCached,
  fetchStockProfile
} from "../components/productProfileCache";
import { useSectionPending } from "./useSectionPending";

function assetTypeOf(p: ProductResolveResult | null | undefined): string {
  return (p?.asset_type || "").trim().toLowerCase();
}

export function useProductOverview(product: () => ProductResolveResult) {
  const profile = ref<FundProfileResult | null>(null);
  const performance = ref<FundPerformanceResult | null>(null);
  const stockProfile = ref<StockProfileResult | null>(null);
  const indexReturns = ref<IndexReturnsResult | null>(null);
  let seq = 0;

  function clear() {
    profile.value = null;
    performance.value = null;
    stockProfile.value = null;
    indexReturns.value = null;
  }

  async function load() {
    const p = product();
    const token = ++seq;
    clear();
    if (!p?.symbol) {
      syncPending(false);
      return;
    }
    const type = assetTypeOf(p);
    if (type === "fund") {
      // 档案与业绩各自降级：业绩失败不拖垮净值/档案，反之亦然
      const [profRes, perfRes] = await Promise.allSettled([
        fetchFundProfile(p.symbol),
        fetchFundPerformance(p.symbol)
      ]);
      if (token !== seq) return;
      profile.value = profRes.status === "fulfilled" ? profRes.value : null;
      performance.value = perfRes.status === "fulfilled" ? perfRes.value : null;
      syncPending(!!profile.value?.nav_pending);
      return;
    }
    syncPending(false);
    try {
      if (type === "stock" || type === "etf") {
        const data = await fetchStockProfile(p.symbol, p.market);
        if (token === seq) stockProfile.value = data;
      } else if (type === "index") {
        const data = await fetchIndexReturnsCached(p.symbol);
        if (token === seq) indexReturns.value = data;
      }
    } catch {
      // 未收录 / 网络异常：概览卡不渲染指标带，不影响其余区块各自降级
      if (token === seq) clear();
    }
  }

  /** 轮询专用：绕过缓存重拉档案；失败维持上一 pending 状态（封顶由 composable 管） */
  async function silentRefetch(): Promise<boolean> {
    const token = ++seq;
    try {
      const fresh = await fetchFundProfileFresh(product().symbol);
      if (token === seq) profile.value = fresh;
      return !!fresh.nav_pending;
    } catch {
      return pending.value;
    }
  }

  const {
    pending,
    preparingTimedOut,
    sync: syncPending
  } = useSectionPending(silentRefetch);

  watch(
    () => [product()?.symbol, product()?.asset_type, product()?.market],
    load,
    { immediate: true }
  );

  return {
    profile,
    performance,
    stockProfile,
    indexReturns,
    pending,
    preparingTimedOut
  };
}
