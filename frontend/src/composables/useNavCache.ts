/**
 * useNavCache —— 前端净值缓存层（#1133 引入，2026-12-22 换掉取数实现）。
 *
 * ## 取数只有一条链路
 *
 * 缓存未命中 → `POST /api/funds/nav/resolve/`（后端统一解析：库内精确 / ≤date 最近一条
 * → 东财窗口 → 新浪最新，并按 T-1 规则回写 `daily_worth`）。
 *
 * **不再直连东财 JSONP**（原 `api/fundNav.ts` 已删除）。三个理由：
 * 1. 直连无法限流：导入一份交割单会有几十只基金，按 code 逐个打源正是被限流的成因；
 * 2. 直连无法落库：拉到就丢，下一次还要再打一遍；后端那条链路会写回 `daily_worth`；
 * 3. 直连的唯一优势是「后端不可用也能拉」，可那时记账 / 导入本身也不可用——
 *    为一个不可用的场景维护第二份契约解析，换来的是「源一改参数整链断」（#1133 实测）。
 *
 * ## 为什么保留 localStorage
 *
 * 净值日更（收盘后一次），历史日期的值永不变；缓存收益极高且**不占后端配额**——
 * 同一个日期重复打开页面零请求。TTL 分级：历史 7 天、当天 10 分钟。
 *
 * ## 口径
 *
 * `getNavs` 默认 `mode=exact`（只认当天）：导入按交割单日期对账、记账按交易日取净值，
 * 拿「≤date 最近一条」顶替会把邻近交易日的净值当成当天的（静默错价）。
 * 需要「当日或之前最近一条」的场景（净值排查 / 补录核对）显式传 `{ mode: "at_or_before" }`。
 */

import { ref } from "vue";
import { resolveFundNavBatch, type FundNavResolution } from "@/api/funds";

// ──────────────────────────────────────────────
// 常量
// ──────────────────────────────────────────────

/** localStorage 键前缀 */
const CACHE_PREFIX = "nav:";

/**
 * TTL 配置（毫秒）。
 * - 历史净值：7 天（历史数据不变，长缓存安全）
 * - 当天净值：10 分钟（交易日盘中可能更新，但实际只在收盘后变一次）
 */
const TTL_HISTORY_MS = 7 * 24 * 60 * 60 * 1000; // 7 天
const TTL_TODAY_MS = 10 * 60 * 1000; // 10 分钟

// ──────────────────────────────────────────────
// 类型
// ──────────────────────────────────────────────

export interface NavCacheEntry {
  unit_nav: number;
  /** 实际命中的净值日（可能早于请求日期：周末 / 节假日 / 当日未发布） */
  nav_date: string;
  /** 是否正好是请求的那一天 */
  exact: boolean;
  /** "db" | "eastmoney" | "sina" */
  source: string;
  /** 写入时间戳（Date.now()），用于 TTL 判定 */
  cached_at: number;
}

export type NavMode = "exact" | "at_or_before";

// ──────────────────────────────────────────────
// 内部工具
// ──────────────────────────────────────────────

function cacheKey(fundCode: string, date: string, mode: NavMode): string {
  return `${CACHE_PREFIX}${fundCode}:${date}:${mode}`;
}

/** 判断目标日期是否为"今天"或"昨天"（需要短 TTL） */
function isRecent(dateStr: string): boolean {
  if (!dateStr) return true;
  const d = new Date(dateStr + "T00:00:00");
  const now = new Date();
  const diffMs = now.getTime() - d.getTime();
  const diffDays = diffMs / (24 * 60 * 60 * 1000);
  return diffDays <= 2; // 今天或昨天视为"近期"
}

function getTTL(dateStr: string): number {
  return isRecent(dateStr) ? TTL_TODAY_MS : TTL_HISTORY_MS;
}

/** 从 localStorage 读取缓存（返回 null 表示未命中或已过期） */
function readCache(
  fundCode: string,
  date: string,
  mode: NavMode
): NavCacheEntry | null {
  try {
    const raw = localStorage.getItem(cacheKey(fundCode, date, mode));
    if (!raw) return null;
    const entry: NavCacheEntry = JSON.parse(raw);
    if (Date.now() - entry.cached_at > getTTL(entry.nav_date || date)) {
      localStorage.removeItem(cacheKey(fundCode, date, mode));
      return null;
    }
    return entry;
  } catch {
    return null;
  }
}

/** 写入 localStorage */
function writeCache(
  fundCode: string,
  date: string,
  mode: NavMode,
  resolution: FundNavResolution
): void {
  try {
    const entry: NavCacheEntry = {
      unit_nav: resolution.unit_nav,
      nav_date: resolution.nav_date,
      exact: resolution.exact,
      source: resolution.source,
      cached_at: Date.now()
    };
    localStorage.setItem(cacheKey(fundCode, date, mode), JSON.stringify(entry));
  } catch {
    // localStorage 满了或其他异常，静默失败不阻塞
  }
}

// ──────────────────────────────────────────────
// Composable
// ──────────────────────────────────────────────

/**
 * 净值缓存的全局单例行为与组件生命周期无关（不需要 watch/computed）；
 * 返回的 `loading` 仅用于 UI 展示加载态。
 */
export function useNavCache() {
  const loading = ref(false);

  /**
   * 批量获取净值（带元数据）：缓存命中不发请求，未命中的**一次**请求取回。
   *
   * 拿不到的代码不在结果里（后端同样不编价格，见 `fund_nav_resolve` 模块说明）。
   */
  async function getNavsWithMeta(
    fundCodes: string[],
    targetDate: string,
    options: { mode?: NavMode } = {}
  ): Promise<Record<string, NavCacheEntry>> {
    const mode: NavMode = options.mode ?? "exact";
    const result: Record<string, NavCacheEntry> = {};
    if (!fundCodes.length || !targetDate) return result;

    const missing: string[] = [];
    for (const code of fundCodes) {
      const cached = readCache(code, targetDate, mode);
      if (cached) result[code] = cached;
      else missing.push(code);
    }
    if (missing.length === 0) return result;

    loading.value = true;
    try {
      const res = await resolveFundNavBatch(missing, targetDate, mode);
      for (const item of res?.data ?? []) {
        if (!item?.fund_code || !(item.unit_nav > 0)) continue;
        writeCache(item.fund_code, targetDate, mode, item);
        const cached = readCache(item.fund_code, targetDate, mode);
        if (cached) result[item.fund_code] = cached;
      }
    } catch (e) {
      // 后端不可用 / 超时：返回已命中的部分，不抛——调用方按「没有数据」处理
      console.warn("[useNavCache] 净值解析失败:", e);
    } finally {
      loading.value = false;
    }

    return result;
  }

  /**
   * 批量获取单位净值（兼容既有调用方）：只返回数字映射。
   *
   * 需要「净值是哪一天」时用 `getNavsWithMeta`（导入预览的跨日提示就靠它）。
   */
  async function getNavs(
    fundCodes: string[],
    targetDate: string,
    options: { mode?: NavMode } = {}
  ): Promise<Record<string, number>> {
    const detailed = await getNavsWithMeta(fundCodes, targetDate, options);
    return Object.fromEntries(
      Object.entries(detailed).map(([code, entry]) => [code, entry.unit_nav])
    );
  }

  /**
   * 获取单只基金在指定日期的单位净值（便捷封装）。
   * 内部走批量路径，仅用于确实只有单只的场景。
   */
  async function getNav(
    fundCode: string,
    targetDate: string,
    options: { mode?: NavMode } = {}
  ): Promise<number | null> {
    const map = await getNavs([fundCode], targetDate, options);
    return map[fundCode] ?? null;
  }

  /**
   * 清除指定基金的所有缓存（用于手动刷新 / 数据修正场景）。
   * 不传参数则清除全部净值缓存。
   */
  function clearCache(fundCode?: string): void {
    try {
      const prefix = fundCode ? `${CACHE_PREFIX}${fundCode}:` : CACHE_PREFIX;
      const keysToRemove: string[] = [];
      for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        if (key?.startsWith(prefix)) keysToRemove.push(key);
      }
      keysToRemove.forEach(key => localStorage.removeItem(key));
    } catch {
      // 静默失败
    }
  }

  return { getNavs, getNavsWithMeta, getNav, clearCache, loading };
}

/**
 * 全局单例实例（供非组件上下文使用，如 utils / stores）。
 * 组件内请用 `useNavCache()` 获取新实例（Vue 会自动管理生命周期）。
 */
export const navCache = useNavCache();
