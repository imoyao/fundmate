import { ref, watch, type Ref } from "vue";
import { useFundTradeDate } from "@/composables/useFundTradeDate";
import type { Position } from "@/api/types";

interface SellNavForm {
  trade_date: string;
  isAfter15: boolean;
  type: string;
  price: number | undefined;
}

/**
 * 卖出侧的净值回填（#980 从 SellForm 拆出）。
 *
 * 交易日期 / 15:00 时点 / 选中持仓任一变化 → 基金按确认日（15:00 后顺延 T+1）拉净值
 * 回填到 `form.price`；股票不处理（价格区间由 useSecurityPriceRange 自己刷新）。
 *
 * 监听刻意**不依赖** `form.price`：把 price 放进依赖列表会让净值回填触发自身，
 * 既可能循环，也可能覆盖用户手改的成交价。
 */
export function useSellNavSync(deps: {
  form: SellNavForm;
  selectedPosition: Ref<Position | null>;
}) {
  const { form, selectedPosition } = deps;
  const {
    confirmDate,
    actualNavDate,
    calcConfirmAndNav,
    reset: resetTradeDate
  } = useFundTradeDate();

  /** 真正拉到的净值，与 form.price 分开：手填成交价后二者会不同，展示必须说真话 */
  const fetchedNav = ref<number | undefined>(undefined);
  /** 系统写进 form.price 的净值；用户改过就置空，之后回填/清空都不再动它（同买入侧） */
  let autoNav: number | null = null;
  let lastSymbol = "";

  // 用户改了价格（不是我们填的那个）⇒ 视为交割单成交价，净值不得覆盖。
  // 卖出没有 pending_nav 链，唯一的伤害就是「按净值重算金额」把 0.828 记成 0.7681。
  watch(
    () => form.price,
    value => {
      if (autoNav != null && value === autoNav) return;
      autoNav = null;
    }
  );

  /** 只清系统填的净值，用户手填价原样保留 */
  function clearAutoNav(): void {
    if (autoNav == null) return;
    form.price = undefined;
    autoNav = null;
  }

  watch(
    [() => form.trade_date, () => form.isAfter15, () => selectedPosition.value],
    async () => {
      if (!selectedPosition.value) return;
      const pos = selectedPosition.value;

      // 换持仓：旧价属于上一只，连用户手填的一起清（否则新标的沿用旧价）
      if (pos.symbol !== lastSymbol) {
        lastSymbol = pos.symbol;
        autoNav = null;
        form.price = undefined;
        fetchedNav.value = undefined;
      }

      if (form.type === "fund" && form.trade_date) {
        const result = await calcConfirmAndNav({
          tradeDate: form.trade_date,
          symbol: pos.symbol,
          isAfter15: form.isAfter15
        });
        if (result?.nav != null) {
          fetchedNav.value = result.nav;
          // 手填成交价优先：只有价格为空、或当前价本就是系统填的，才允许回填。
          if (form.price == null || autoNav != null) {
            form.price = result.nav;
            autoNav = result.nav;
          }
        } else {
          fetchedNav.value = undefined;
          clearAutoNav(); // 净值拉不到时只撤掉系统填的，用户按交割单填的价留下
        }
      }
      // 股票价格区间由 useSecurityPriceRange 随持仓/交易日自动刷新（#948 统一约束）
    }
  );

  return {
    confirmDate,
    actualNavDate,
    fetchedNav,
    calcConfirmAndNav,
    resetTradeDate
  };
}
