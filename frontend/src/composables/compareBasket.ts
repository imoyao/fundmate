/**
 * 产品对比篮子（#1969）：独立于自选的第二只篮子，按品类分桶、同品类不混比。
 *
 * 设计契约（PR #1971 / docs/design/fund-compare-design.md §10）：
 * - 最少 2 个才能开始对比；上限按品类（基金 / 指数 5，经理 4）；
 * - 篮子状态跨页常驻，走 `useSyncedPreference` 本地缓存 + 云端偏好（键 `compare-basket`）；
 *   user_preferences 只接受 JSON 对象，故云端值包一层 `{ buckets, names? }`，不存裸数组；
 * - `names` 是按品类的 `symbol → 展示名称` 映射（§10.1）：老数据没有该字段照常可用，
 *   名称只用于展示，缺失时回退 symbol，不影响桶内去重与上限；
 * - 加入对比不写自选、反之亦然，且与「设提醒不写自选」同一条纪律。
 */
import { computed } from "vue";
import { PREFERENCE_KEYS } from "@/api/preferenceKeys";
import { useSyncedPreference } from "@/composables/useSyncedPreference";
import {
  COMPARE_KINDS,
  COMPARE_KIND_LABELS,
  COMPARE_LIMITS,
  COMPARE_MIN,
  kindFromPath,
  type CompareKind
} from "@/composables/compareKinds";

// 品类常量与纯函数放在 compareKinds（无副作用），这里 re-export 保持既有 import 路径不变
export {
  COMPARE_KINDS,
  COMPARE_KIND_LABELS,
  COMPARE_LIMITS,
  COMPARE_MIN,
  kindFromPath
};
export type { CompareKind };

/** 按品类的 symbol → 展示名称映射（可选；老数据无此字段） */
export type CompareNames = Partial<Record<CompareKind, Record<string, string>>>;

export interface CompareBasketValue {
  buckets: Record<CompareKind, string[]>;
  names?: CompareNames;
}

const EMPTY_BASKET: CompareBasketValue = {
  buckets: { fund: [], index: [], manager: [] },
  names: {}
};

/**
 * 对比页 / 槽位 / 走势 / 浮栏统一的多序列分类色令牌。
 *
 * 读 `--cat-01..08`（§10.2 新增的莫兰迪分类色），**不再复用 `--chart-*`**：
 * 后者是暖色梯度，多线并排时分不清谁是谁。保留导出名以兼容既有引用。
 */
export const COMPARE_DOT_TOKENS = [
  "--cat-01",
  "--cat-02",
  "--cat-03",
  "--cat-04",
  "--cat-05",
  "--cat-06",
  "--cat-07",
  "--cat-08"
] as const;

/** 校验并收敛 names：只收非空 string→string，其余静默忽略（不因脏数据整篮失效） */
function normalizeNames(raw: unknown): CompareNames {
  const out: CompareNames = {};
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return out;
  const src = raw as Record<string, unknown>;
  for (const kind of COMPARE_KINDS) {
    const perKind = src[kind];
    if (!perKind || typeof perKind !== "object" || Array.isArray(perKind)) {
      continue;
    }
    const entries: Record<string, string> = {};
    for (const [symbol, name] of Object.entries(
      perKind as Record<string, unknown>
    )) {
      if (typeof name !== "string") continue;
      const trimmed = name.trim();
      if (!symbol || !trimmed) continue;
      entries[symbol] = trimmed;
    }
    if (Object.keys(entries).length) out[kind] = entries;
  }
  return out;
}

export function normalizeBasket(raw: unknown): CompareBasketValue | null {
  if (!raw || typeof raw !== "object") return null;
  const srcRaw = raw as { buckets?: unknown; names?: unknown };
  const buckets = srcRaw.buckets;
  if (!buckets || typeof buckets !== "object") return null;
  const src = buckets as Record<string, unknown>;
  const out: CompareBasketValue = {
    buckets: { fund: [], index: [], manager: [] },
    names: {}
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
  // 老数据没有 names：得到空映射，其余行为不变
  out.names = normalizeNames(srcRaw.names);
  return out;
}

/** 去掉某个品类下指定 symbol（或整品类）的名称，避免桶清理后残留 */
function omitNames(
  names: CompareNames | undefined,
  kind: CompareKind,
  symbol?: string
): CompareNames | undefined {
  if (!names || !names[kind]) return names;
  const next = { ...names };
  if (symbol === undefined) {
    delete next[kind];
    return next;
  }
  const perKind = { ...names[kind] };
  delete perKind[symbol];
  if (Object.keys(perKind).length) next[kind] = perKind;
  else delete next[kind];
  return next;
}

/**
 * 纯函数：写入名称映射（空名不写；未变化返回 null 便于调用方跳过保存）。
 * 只影响展示名，不动桶成员。
 */
export function recordCompareName(
  current: CompareBasketValue,
  kind: CompareKind,
  symbol: string,
  name: string
): CompareBasketValue | null {
  const trimmed = typeof name === "string" ? name.trim() : "";
  if (!symbol || !trimmed) return null;
  const perKind = current.names?.[kind] ?? {};
  if (perKind[symbol] === trimmed) return null;
  return {
    buckets: current.buckets,
    names: {
      ...(current.names ?? {}),
      [kind]: { ...perKind, [symbol]: trimmed }
    }
  };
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
      buckets: { ...current.buckets, [kind]: nextList },
      names: omitNames(current.names, kind, symbol)
    };
    return { action: "removed", basket };
  }
  const limit = COMPARE_LIMITS[kind];
  if (list.length >= limit) {
    return { action: "limit", limit, basket: current };
  }
  const basket: CompareBasketValue = {
    buckets: { ...current.buckets, [kind]: [...list, symbol] },
    names: current.names
  };
  return { action: "added", basket };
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

  /** 记住展示名称（空名忽略）；与桶分离，不影响上限与去重 */
  function rememberName(kind: CompareKind, symbol: string, name: string) {
    const next = recordCompareName(basket.value, kind, symbol, name);
    if (next) basketPref.save(next);
  }

  /** 展示名称：无记录时回退 symbol（老数据 / 未传 name 的入口） */
  function nameOf(kind: CompareKind, symbol: string): string {
    return basket.value.names?.[kind]?.[symbol] || symbol;
  }

  function remove(kind: CompareKind, symbol: string): void {
    const list = symbolsOf(kind).filter(s => s !== symbol);
    basketPref.save({
      buckets: { ...basket.value.buckets, [kind]: list },
      names: omitNames(basket.value.names, kind, symbol)
    });
  }

  function clear(kind: CompareKind): void {
    basketPref.save({
      buckets: { ...basket.value.buckets, [kind]: [] },
      names: omitNames(basket.value.names, kind)
    });
  }

  function syncFromUrl(kind: CompareKind, symbols: string[]): void {
    const limited = [...new Set(symbols)].slice(0, COMPARE_LIMITS[kind]);
    basketPref.save({
      buckets: { ...basket.value.buckets, [kind]: limited },
      // 已有 names 照旧保留（URL 分享只描述成员，不负责展示名）
      names: basket.value.names
    });
  }

  return {
    basket,
    symbolsOf,
    countOf,
    has,
    toggle,
    rememberName,
    nameOf,
    remove,
    clear,
    syncFromUrl,
    load: basketPref.load
  };
}
