import { ref, watch } from "vue";
import {
  getAdvisorAdjusts,
  getAdvisorHoldings,
  type AdvisorAdjustGroup,
  type AdvisorAdjustsResult,
  type AdvisorHoldingItem,
  type AdvisorHoldingsResult
} from "@/api/funds";
import { unwrap } from "./quickViewModel";

/**
 * #1468 成分与调仓：抽屉打开时**按需**拉取。
 *
 * 不进列表主请求——只有点开速览的组合才需要，上百只组合全量带明细会拖慢列表。
 * 三个触发条件（打开 / 换标的 / 品类是投顾组合）缺一不拉，与原先的 watch 源一致。
 */
export function useQuickViewDetail(opts: {
  open: () => boolean;
  symbol: () => string | undefined;
  isPortfolio: () => boolean;
}) {
  const detailLoading = ref(false);
  const detailError = ref("");
  const holdingsCount = ref(0);
  const missingCount = ref(0);
  /** 成分基金列表（按占比降序）：抽屉要列出它们，不只给一个「N 只」计数 */
  const holdingsList = ref<AdvisorHoldingItem[]>([]);
  /** 最近一次调仓（`adjusts[0]`）：用户要「做一个最近的调仓就可以了，没有必要显示太多」 */
  const latestAdjust = ref<AdvisorAdjustGroup | null>(null);

  async function loadDetail(symbol: string) {
    detailLoading.value = true;
    detailError.value = "";
    holdingsCount.value = 0;
    missingCount.value = 0;
    holdingsList.value = [];
    latestAdjust.value = null;
    try {
      const [hRes, aRes] = await Promise.all([
        getAdvisorHoldings(symbol),
        getAdvisorAdjusts(symbol, 3)
      ]);
      const h = unwrap<AdvisorHoldingsResult>(hRes);
      const holdings = h?.holdings ?? [];
      holdingsCount.value = holdings.length;
      missingCount.value = holdings.filter(x => !x.in_local_db).length;
      // 按当前占比降序：读者看的是「组合里有什么、各占多少」
      holdingsList.value = [...holdings].sort(
        (x, y) => (y.after_ratio ?? 0) - (x.after_ratio ?? 0)
      );

      const a = unwrap<AdvisorAdjustsResult>(aRes);
      // 只取最近一次调仓：历史调仓在详情页看，抽屉里给最近一次足够
      latestAdjust.value = a?.adjusts?.[0] ?? null;
    } catch {
      detailError.value = "明细加载失败";
    } finally {
      detailLoading.value = false;
    }
  }

  watch(
    () => [opts.open(), opts.symbol(), opts.isPortfolio()] as const,
    ([open, symbol, isPf]) => {
      if (!open || !isPf || !symbol) return;
      void loadDetail(String(symbol));
    },
    { immediate: true }
  );

  return {
    detailLoading,
    detailError,
    holdingsCount,
    missingCount,
    holdingsList,
    latestAdjust
  };
}
