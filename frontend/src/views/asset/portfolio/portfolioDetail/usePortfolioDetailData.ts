import { ref, type Ref } from "vue";
import {
  getPortfolio,
  getPortfolioHoldings,
  type PortfolioDetail
} from "@/api/portfolio";
import { getLedgers } from "@/api/ledger";
import { errorMessageOf, errorStatusOf } from "@/utils/errorMessage";
import {
  type LinkedLedger,
  type PortfolioHolding,
  unwrapList
} from "./portfolioDetailModel";

/**
 * 组合详情的数据加载与三态（#3856）。
 *
 * 详情本体失败**不再把用户踢回列表**（旧实现 catch 里 `router.replace` 到组合列表，
 * 丢失 URL 与上下文，反复点开都被踢回）。改为两种原地态：
 * - `detailError`：网络 / 服务异常，可重试；
 * - `detailNotFound`：后端明确 404（组合确实不存在）。
 *
 * 子区块（关联账户 / 持仓）失败仍静默置空——那属于子数据静默卡（#3860），本 composable
 * 保持原行为以免两卡范围重叠。
 */
export function usePortfolioDetailData(portfolioId: Ref<number>) {
  const loading = ref(true);
  const portfolio = ref<PortfolioDetail | null>(null);
  const linkedLedgers = ref<LinkedLedger[]>([]);
  const holdings = ref<PortfolioHolding[]>([]);
  const detailError = ref(false);
  const detailErrorMsg = ref("");
  const detailNotFound = ref(false);

  async function fetchLinkedLedgers() {
    try {
      const res = await getLedgers();
      linkedLedgers.value = unwrapList<LinkedLedger>(res).filter(
        l => l.portfolio_id === portfolioId.value
      );
    } catch {
      linkedLedgers.value = [];
    }
    await fetchHoldings();
  }

  async function fetchHoldings() {
    if (linkedLedgers.value.length === 0) {
      holdings.value = [];
      return;
    }
    try {
      const res = await getPortfolioHoldings(portfolioId.value);
      holdings.value = unwrapList<PortfolioHolding>(res);
    } catch {
      holdings.value = [];
    }
  }

  async function fetchDetail() {
    loading.value = true;
    detailError.value = false;
    detailNotFound.value = false;
    try {
      const res = await getPortfolio(portfolioId.value);
      portfolio.value = res.data as PortfolioDetail;
      await fetchLinkedLedgers();
    } catch (e) {
      // #3856：失败不再踢回列表，改原地错误态；404 与网络/服务异常分开表达
      portfolio.value = null;
      if (errorStatusOf(e) === 404) {
        detailNotFound.value = true;
      } else {
        detailError.value = true;
        detailErrorMsg.value = errorMessageOf(e) || "加载组合信息失败";
      }
    } finally {
      loading.value = false;
    }
  }

  return {
    loading,
    portfolio,
    linkedLedgers,
    holdings,
    detailError,
    detailErrorMsg,
    detailNotFound,
    fetchDetail,
    fetchLinkedLedgers,
    fetchHoldings
  };
}
