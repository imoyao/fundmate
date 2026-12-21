/**
 * 「添加预警」多选状态（源 CNB #1684 三轮：ui-ux 系统性意见第 3 条）。
 *
 * 从弹窗组件里拆出来，是因为这三件事最容易出错、且都能纯逻辑单测：
 * ① 按 symbol 去重（跨页签切换后同一只不能选成两条）；
 * ② 按剩余额度封顶（`selectableLimit`）——选满了要**给反馈**，不能静默吞掉点击；
 * ③ 「全选本页」只作用于**当前页签的可见集合**，且是增量补齐（不动其它页签的选择）。
 */
import { computed, ref } from "vue";
import { ElMessage } from "element-plus";
import type { WatchlistAlertQuota } from "@/api/watchlistAlerts";
import { selectableLimit } from "../alertCenterModel";

/** 选中的标的：行身份是业务键（#3854），`itemId` 只在已有自选行时给出 */
export interface AddAlertTarget {
  /** 业务键字符串 `symbol|market|venue|asset_type`（与后端 `item.key` 同口径） */
  key: string;
  itemId: number | null;
  symbol: string;
  name: string;
  asset_type?: string | null;
  venue?: string | null;
  market?: string | null;
}

/**
 * 业务键字符串（与后端 `item.key` 同口径：`symbol|market|venue|asset_type`）。
 * 行身份不再保证有数字 id（#3854），选中的标的靠它对齐一览行。
 */
export function targetKey(parts: {
  symbol: string;
  market?: string | null;
  venue?: string | null;
  asset_type?: string | null;
}): string {
  return [
    parts.symbol,
    parts.market ?? "",
    parts.venue ?? "",
    parts.asset_type ?? ""
  ].join("|");
}

/** 一览行 → 选中项（自选 / 持仓两侧都在这里收口，避免各调用点手抄口径） */
export function rowTargetOf(row: {
  item: {
    key: string;
    id: number | null;
    symbol: string;
    name: string;
    market: string;
    asset_type?: string | null;
    venue?: string | null;
  };
}): AddAlertTarget {
  return {
    key: row.item.key,
    itemId: row.item.id,
    symbol: row.item.symbol,
    name: row.item.name,
    market: row.item.market,
    asset_type: row.item.asset_type ?? null,
    venue: row.item.venue ?? null
  };
}

/** 全市场搜索结果 → 选中项（此时还没有一览行，key 由业务键四段现算） */
export function searchTargetOf(hit: {
  symbol: string;
  name: string;
  type: string;
  market: string;
  venue: string;
}): AddAlertTarget {
  return {
    key: targetKey({
      symbol: hit.symbol,
      market: hit.market,
      venue: hit.venue,
      asset_type: hit.type
    }),
    itemId: null,
    symbol: hit.symbol,
    name: hit.name,
    asset_type: hit.type ?? null,
    venue: hit.venue ?? null,
    market: hit.market ?? null
  };
}

export function useAlertTargetPicker(quota: () => WatchlistAlertQuota | null) {
  const picked = ref<AddAlertTarget[]>([]);
  const pickedSymbols = computed(
    () => new Set(picked.value.map(t => t.symbol))
  );

  /** 本次最多可勾选几只（剩余额度；不限/未知时 null = 不设限） */
  const limit = computed(() => selectableLimit(quota()));

  function clear(): void {
    picked.value = [];
  }

  function isPicked(symbol: string): boolean {
    return pickedSymbols.value.has(symbol);
  }

  function toggle(target: AddAlertTarget): void {
    if (isPicked(target.symbol)) {
      picked.value = picked.value.filter(t => t.symbol !== target.symbol);
      return;
    }
    if (limit.value != null && picked.value.length >= limit.value) {
      ElMessage.warning(`本次最多可选 ${limit.value} 只（受剩余提醒额度限制）`);
      return;
    }
    picked.value = [...picked.value, target];
  }

  /** 该页签的可见集合是否已全部选中 */
  function allPickedOf(pageSymbols: string[]): boolean {
    return (
      pageSymbols.length > 0 &&
      pageSymbols.every(s => pickedSymbols.value.has(s))
    );
  }

  /**
   * 该页签「选了一部分」——全选框走 indeterminate 半选态。
   * 典型场景：额度封顶（本页 10 只、只剩 2 条额度），全选后本页只勾上 2 只，
   * 若仍画成「未选中」会让人以为全选没生效。
   */
  function partiallyPickedOf(pageSymbols: string[]): boolean {
    return (
      pageSymbols.some(s => pickedSymbols.value.has(s)) &&
      !allPickedOf(pageSymbols)
    );
  }

  /**
   * 全选本页（checked=已全选时改为取消本页）。
   * `pool` 是当前页签的候选（顺序即展示顺序），`pageSymbols` 是它的 symbol 列表。
   */
  function toggleSelectAll(
    pool: AddAlertTarget[],
    pageSymbols: string[]
  ): void {
    if (!pageSymbols.length) return;
    if (allPickedOf(pageSymbols)) {
      const page = new Set(pageSymbols);
      picked.value = picked.value.filter(t => !page.has(t.symbol));
      return;
    }
    const room =
      limit.value == null
        ? Infinity
        : Math.max(0, limit.value - picked.value.length);
    const toAdd = pool.filter(t => !pickedSymbols.value.has(t.symbol));
    if (room === 0) {
      // 额度已经用光（本页一只都加不进来）。不写「只够再选 0 只」——
      // 那句话读起来像「还能选 0 只」的绕口令，用户看到的是「点了没反应」。
      ElMessage.warning(`本次最多可选 ${limit.value} 只（受剩余提醒额度限制）`);
      return;
    }
    if (room < toAdd.length) {
      ElMessage.warning(
        `剩余额度只够再选 ${room} 只，已选前 ${room} 只（受剩余提醒额度限制）`
      );
    }
    picked.value = [...picked.value, ...toAdd.slice(0, room)];
  }

  return {
    picked,
    pickedSymbols,
    limit,
    isPicked,
    allPickedOf,
    partiallyPickedOf,
    toggle,
    toggleSelectAll,
    clear
  };
}
