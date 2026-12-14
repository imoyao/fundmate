// 深链定位：把「要指向的那一行」滚进视野并给焦点（#3557）。
//
// WHY 单独成 composable
//   它和渲染没有关系（只碰 DOM），却要跟着 `items` 与 `highlightSymbol` 两路变化重算。
//   留在 `DiagnosisSignalList.vue` 里会把那个组件顶过 400 行门禁（#980），
//   而按「逻辑不该住在页面/大组件里」的分法，它本来就该独立。
//
// 状态归属：Map 与「已定位」标记都**只在本 composable 的闭包里**，不放响应式——
//   它们是副作用的过程量，不是视图状态；一旦变成 ref，每次滚动都会触发一次重渲染。
import { nextTick, watch, type WatchSource } from "vue";

export interface RowHighlight {
  /** 交给模板的 `:ref`：`el => registerRow(row.symbol, el)` */
  registerRow: (symbol: string, el: unknown) => void;
}

export function useRowHighlight(
  highlightSymbol: () => string | null,
  source: () => unknown
): RowHighlight {
  /**
   * 行元素按标的登记。
   *
   * 用 Map 而不是「数组按下标」：条目会被状态档过滤，下标与标的的对应关系
   * 每次筛选都变，按下标取会滚到一个无关的行。
   */
  const rowEls = new Map<string, HTMLElement>();

  function registerRow(symbol: string, el: unknown): void {
    if (el instanceof HTMLElement) rowEls.set(symbol, el);
    else rowEls.delete(symbol);
  }

  /**
   * 已定位过的标的。只在**换了一个标的**时再滚一次：
   * 每次 `items` 变化都滚会抢走用户自己的滚动位置（刷新后页面跳回顶部）。
   */
  let appliedSymbol: string | null = null;

  watch(
    [highlightSymbol as WatchSource<string | null>, source],
    async () => {
      const symbol = highlightSymbol();
      if (!symbol || appliedSymbol === symbol) return;
      await nextTick();
      const el = rowEls.get(symbol);
      // 目标不在当前列表里（已清仓 / 被状态档筛掉）：不滚、不标已定位，
      // 等外层把「该标的当前没有信号」的说明渲染出来
      if (!el) return;
      appliedSymbol = symbol;
      el.scrollIntoView({ block: "center" });
      el.focus({ preventScroll: true });
    },
    { immediate: true }
  );

  return { registerRow };
}
