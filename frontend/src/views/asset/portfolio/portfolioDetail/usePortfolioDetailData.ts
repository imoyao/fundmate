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
 * 组合详情的数据加载与三态（#3856 / #3860）。
 *
 * 详情本体失败**不再把用户踢回列表**（旧实现 catch 里 `router.replace` 到组合列表，
 * 丢失 URL 与上下文，反复点开都被踢回）。改为两种原地态：
 * - `detailError`：网络 / 服务异常，可重试；
 * - `detailNotFound`：后端明确 404（组合确实不存在）。
 *
 * 子区块（#3860）：关联账户 / 持仓接口失败时不再静默置空（那会被读成「无账户 / 无持仓」
 * 诱发误操作），各自置 `linkedLedgersError` / `holdingsError`，由对应卡片渲染错误态 + 重试。
 * 账户取不到 ⇒ 持仓无从归属，一并标记 `holdingsError`，避免误显「无持仓」。
 */
export function usePortfolioDetailData(portfolioId: Ref<number>) {
  const loading = ref(true);
  const portfolio = ref<PortfolioDetail | null>(null);
  const linkedLedgers = ref<LinkedLedger[]>([]);
  const holdings = ref<PortfolioHolding[]>([]);
  const detailError = ref(false);
  const detailErrorMsg = ref("");
  const detailNotFound = ref(false);
  /** 关联账户接口失败（#3860）：区分「确实没关联」与「这次没取到」 */
  const linkedLedgersError = ref(false);
  /** 持仓接口失败（#3860）：同上；账户失败时一并置位 */
  const holdingsError = ref(false);

  async function fetchLinkedLedgers() {
    linkedLedgersError.value = false;
    try {
      const res = await getLedgers();
      linkedLedgers.value = unwrapList<LinkedLedger>(res).filter(
        l => l.portfolio_id === portfolioId.value
      );
    } catch {
      linkedLedgers.value = [];
      linkedLedgersError.value = true;
      // 账户取不到 ⇒ 持仓无从归属，一并标记，避免误显「无持仓」
      holdingsError.value = true;
    }
    await fetchHoldings();
  }

  async function fetchHoldings() {
    if (linkedLedgers.value.length === 0) {
      holdings.value = [];
      // 若因账户失败已标记则保留；否则是「确实无账户 / 无持仓」的真实空态
      return;
    }
    holdingsError.value = false;
    try {
      const res = await getPortfolioHoldings(portfolioId.value);
      holdings.value = unwrapList<PortfolioHolding>(res);
    } catch {
      holdings.value = [];
      holdingsError.value = true;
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
    linkedLedgersError,
    holdingsError,
    fetchDetail,
    fetchLinkedLedgers,
    fetchHoldings
  };
}
