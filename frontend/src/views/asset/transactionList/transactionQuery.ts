/**
 * 交易流水筛选/分页/视图的 URL query 持久化（#3865）。
 *
 * 口径（与页面既有 `?symbol=` 机制对齐）：
 * - 默认值不写进 URL（URL 只带非默认筛选，分享链接干净）；
 * - 未知 query 原样保留（不吞调用方额外参数，如埋点/来源）；
 * - query 值用 `String()` 收敛、重复键取第一个（与 applySymbolFromQuery 同口径，
 *   否则 `?type=a&type=b` 变数组会被 axios 序列化成 `type[]=` 静默筛错）；
 * - 写用 `router.replace`（不污染历史，后退回到进入流水页之前）。
 *
 * 编解码是纯函数，可脱离 vue-router 单测往返；composable 只做 watch 接线。
 */
import { watch, type Ref } from "vue";
import {
  useRoute,
  useRouter,
  type LocationQuery,
  type LocationQueryValue
} from "vue-router";
import {
  defaultFilters,
  type TransactionFilters
} from "./transactionListModel";

type QueryValue = LocationQueryValue | LocationQueryValue[] | undefined;

/** 本模块管理的 query 键；其余键在写回时原样保留 */
const MANAGED_KEYS = [
  "type",
  "asset",
  "status",
  "range",
  "from",
  "to",
  "ledger",
  "page",
  "size",
  "view",
  "symbol"
] as const;

export interface TransactionQueryState {
  filters: TransactionFilters;
  currentPage: number;
  pageSize: number;
  viewMode: string;
}

function pick(raw: QueryValue): string {
  const v = Array.isArray(raw) ? raw[0] : raw;
  return v ? String(v) : "";
}

function positiveInt(raw: string, fallback: number): number {
  const n = Number(raw);
  return Number.isInteger(n) && n > 0 ? n : fallback;
}

/**
 * 从 query 恢复状态；缺省/非法值回落默认，不让 URL 把筛选带进脏状态。
 * 日期用 `new Date("YYYY-MM-DD")`（UTC 午夜），与 buildFilterParams 的
 * `toISOString().slice(0,10)` 往返一致。
 */
export function decodeTransactionQuery(
  query: LocationQuery
): TransactionQueryState {
  const filters = defaultFilters();
  filters.type = pick(query.type);
  filters.assetType = pick(query.asset);
  filters.status = pick(query.status);
  filters.timeRange = pick(query.range);
  filters.symbol = pick(query.symbol);
  const ledgerRaw = pick(query.ledger);
  filters.ledgerId = ledgerRaw ? positiveInt(ledgerRaw, 0) || null : null;
  const from = pick(query.from);
  const to = pick(query.to);
  filters.customDate =
    from &&
    to &&
    !Number.isNaN(Date.parse(from)) &&
    !Number.isNaN(Date.parse(to))
      ? [new Date(from), new Date(to)]
      : null;
  return {
    filters,
    currentPage: positiveInt(pick(query.page), 1),
    pageSize: positiveInt(pick(query.size), 10),
    viewMode: pick(query.view) === "timeline" ? "timeline" : "table"
  };
}

/** 把状态写进 query；默认值不写、未知键保留 */
export function encodeTransactionQuery(
  state: TransactionQueryState,
  base: LocationQuery = {}
): LocationQuery {
  const next: LocationQuery = { ...base };
  for (const key of MANAGED_KEYS) delete next[key];
  const { filters, currentPage, pageSize, viewMode } = state;
  if (filters.type) next.type = filters.type;
  if (filters.assetType) next.asset = filters.assetType;
  if (filters.status) next.status = filters.status;
  if (filters.timeRange) next.range = filters.timeRange;
  if (filters.symbol) next.symbol = filters.symbol;
  if (filters.ledgerId !== null) next.ledger = String(filters.ledgerId);
  if (filters.customDate) {
    next.from = filters.customDate[0].toISOString().slice(0, 10);
    next.to = filters.customDate[1].toISOString().slice(0, 10);
  }
  if (currentPage !== 1) next.page = String(currentPage);
  if (pageSize !== 10) next.size = String(pageSize);
  if (viewMode !== "table") next.view = viewMode;
  return next;
}

/** 两个 query 是否等价（按值，不按引用；数组取首值，与 pick 同口径） */
export function sameQuery(a: LocationQuery, b: LocationQuery): boolean {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const key of keys) {
    if (pick(a[key]) !== pick(b[key])) return false;
  }
  return true;
}

/**
 * 把页面状态与 URL query 双向接线。
 * @param refs 页面的筛选/页码/视图 ref（由页面持有，composable 不新造状态）
 * @param onExternalChange 外部导航（后退/前进/新 URL）恢复状态后的回调——页面据此重取
 */
export function useTransactionQuery(
  refs: {
    filters: Ref<TransactionFilters>;
    currentPage: Ref<number>;
    pageSize: Ref<number>;
    viewMode: Ref<string>;
  },
  onExternalChange: () => void
) {
  const route = useRoute();
  const router = useRouter();
  /** 自己发起的 replace 尚未落定：期间忽略 query watch，避免中间态把状态回退 */
  let pendingWrites = 0;

  const snapshot = (): TransactionQueryState => ({
    filters: refs.filters.value,
    currentPage: refs.currentPage.value,
    pageSize: refs.pageSize.value,
    viewMode: refs.viewMode.value
  });

  /** 从 URL 恢复到本地状态（onMounted 与外部导航都走这里） */
  function applyQuery() {
    const decoded = decodeTransactionQuery(route.query);
    refs.filters.value = decoded.filters;
    refs.currentPage.value = decoded.currentPage;
    refs.pageSize.value = decoded.pageSize;
    refs.viewMode.value = decoded.viewMode;
  }

  /** 本地状态 → URL（replace，不污染历史；等价时不写） */
  function syncQuery() {
    const next = encodeTransactionQuery(snapshot(), route.query);
    if (sameQuery(route.query, next)) return;
    pendingWrites++;
    void router
      .replace({ query: next })
      .catch(() => undefined)
      .finally(() => {
        pendingWrites--;
      });
  }

  // 外部导航（后退/前进/新 URL）→ 恢复状态 + 重取；自己 replace 的等价变化忽略
  watch(
    () => route.query,
    (next, prev) => {
      if (pendingWrites > 0 || sameQuery(next, prev)) return;
      if (sameQuery(next, encodeTransactionQuery(snapshot(), next))) return;
      applyQuery();
      onExternalChange();
    },
    { deep: true }
  );

  // 本地状态变化 → 写 URL（不依赖各筛选控件是否 emit change，视图切换也覆盖）
  watch(
    [refs.filters, refs.currentPage, refs.pageSize, refs.viewMode],
    () => syncQuery(),
    { deep: true }
  );

  return { applyQuery, syncQuery };
}
