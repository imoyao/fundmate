/**
 * 产品对比篮子（#1969）：独立于自选的第二只篮子，按品类分桶、同品类不混比。
 *
 * 设计契约（PR #1971 / frontend/design.md）：
 * - 最少 2 个才能开始对比；上限按品类（基金 / 指数 5，经理 4）；
 * - 篮子状态跨页常驻，走 `useSyncedPreference` 本地缓存 + 云端偏好（键 `compare-basket`）；
 *   user_preferences 只接受 JSON 对象，故云端值包一层 `{ buckets }`，不存裸数组；
 * - 加入对比不写自选、反之亦然，且与「设提醒不写自选」同一条纪律。
 */
import { computed } from "vue";
import { PREFERENCE_KEYS } from "@/api/preferenceKeys";
import { useSyncedPreference } from "@/composables/useSyncedPreference";

export type CompareKind = "fund" | "index" | "manager";

export interface CompareBasketValue {
  buckets: Record<CompareKind, string[]>;
}

export const COMPARE_KINDS: readonly CompareKind[] = [
  "fund",
  "index",
  "manager"
];

/** 前端上限与后端闸门一致；的统一来源在这里，后端响应 limits 若在则覆盖显示 */
export const COMPARE_LIMITS: Record<CompareKind, number> = {
  fund: 5,
  index: 5,
  manager: 4
};

export const COMPARE_MIN = 2;

export const COMPARE_KIND_LABELS: Record<CompareKind, string> = {
  fund: "基金",
  index: "指数",
  manager: "基金经理"
};

const EMPTY_BASKET: CompareBasketValue = {
  buckets: { fund: [], index: [], manager: [] }
};

/** 图表 / 槽位色点顺序：读 --chart-01..08 令牌，不在业务代码写死色值 */
export const COMPARE_DOT_TOKENS = [
  "--chart-01",
  "--chart-02",
  "--chart-03",
  "--chart-04",
  "--chart-05",
  "--chart-06",
  "--chart-07",
  "--chart-08"
] as const;

export function normalizeBasket(raw: unknown): CompareBasketValue | null {
  if (!raw || typeof raw !== "object") return null;
  const buckets = (raw as { buckets?: unknown }).buckets;
  if (!buckets || typeof buckets !== "object") return null;
  const src = buckets as Record<string, unknown>;
  const out: CompareBasketValue = {
    buckets: { fund: [], index: [], manager: [] }
  };
  for (const kind of COMPARE_KINDS) {
    const list = src[kind];
    if (list == null) continue;
    if (!Array.isArray(list)) return null;
    const seen = new Set<string>();
    const limit = COMPARE_LIMITS[kind];
    for (const item of list) {
      if (typeof item !== "string" || !item) return null;
      if (seen.has(item)) continue;
      seen.add(item);
      if (out.buckets[kind].length < limit) out.buckets[kind].push(item);
    }
  }
  return out;
}

export type ToggleResult =
  | { action: "added"; basket: CompareBasketValue }
  | { action: "removed"; basket: CompareBasketValue }
  | { action: "limit"; limit: number; basket: CompareBasketValue };

/** 纯函数：加入 / 移出对比篮子，去重保序、达上限拒绝（不静默截断） */
export function toggleCompareSymbol(
  current: CompareBasketValue,
  kind: CompareKind,
  symbol: string
): ToggleResult {
  const list = current.buckets[kind] ?? [];
  const nextList = list.filter(s => s !== symbol);
  if (nextList.length !== list.length) {
    const basket: CompareBasketValue = {
      buckets: { ...current.buckets, [kind]: nextList }
    };
    return { action: "removed", basket };
  }
  const limit = COMPARE_LIMITS[kind];
  if (list.length >= limit) {
    return { action: "limit", limit, basket: current };
  }
  const basket: CompareBasketValue = {
    buckets: { ...current.buckets, [kind]: [...list, symbol] }
  };
  return { action: "added", basket };
}

export function kindFromPath(segment?: string | null): CompareKind | null {
  if (segment === "fund" || segment === "index" || segment === "manager") {
    return segment;
  }
  return null;
}

/** 模块单例：页面与浮栏共享同一份篮子，避免两处各读一次偏好 */
const basketPref = useSyncedPreference<CompareBasketValue>({
  cloudKey: PREFERENCE_KEYS.COMPARE_BASKET,
  localKey: "compare-basket-local",
  normalize: normalizeBasket,
  defaultValue: EMPTY_BASKET,
  store: "localStorage"
});

export function useCompareBasket() {
  const basket = computed(() => basketPref.value.value);
  const symbolsOf = (kind: CompareKind) => basket.value.buckets[kind] ?? [];
  const countOf = (kind: CompareKind) => symbolsOf(kind).length;
  const has = (kind: CompareKind, symbol: string) =>
    symbolsOf(kind).includes(symbol);

  function toggle(kind: CompareKind, symbol: string): ToggleResult {
    const res = toggleCompareSymbol(basket.value, kind, symbol);
    if (res.action !== "limit") basketPref.save(res.basket);
    return res;
  }

  function remove(kind: CompareKind, symbol: string): void {
    const list = symbolsOf(kind).filter(s => s !== symbol);
    basketPref.save({
      buckets: { ...basket.value.buckets, [kind]: list }
    });
  }

  function clear(kind: CompareKind): void {
    basketPref.save({
      buckets: { ...basket.value.buckets, [kind]: [] }
    });
  }

  function syncFromUrl(kind: CompareKind, symbols: string[]): void {
    const limited = [...new Set(symbols)].slice(0, COMPARE_LIMITS[kind]);
    basketPref.save({
      buckets: { ...basket.value.buckets, [kind]: limited }
    });
  }

  return {
    basket,
    symbolsOf,
    countOf,
    has,
    toggle,
    remove,
    clear,
    syncFromUrl,
    load: basketPref.load
  };
}
