import { watch, type Ref } from "vue";
import {
  useSharesLinkage,
  type SharesLinkageMode
} from "@/composables/useSharesLinkage";
import { amountFromShares } from "@/utils/tradeAmountMath";

interface SharesLinkageForm {
  buyAmount: number | undefined;
  shares: number | undefined;
  fee: number | undefined;
  price: number | undefined;
}

/**
 * 记一笔（`BuyForm`）的「金额 / 手续费 / 份额 / 净值」联动。
 *
 * 实现已上提为通用 composable `@/composables/useSharesLinkage`（2026-11-15）：
 * 对账工作台的补录弹窗也要同一份口径（owner 指出「基金买入按金额自动算份额，
 * 补录却不遵守」），而两边字段名不同（这边是 `buyAmount / shares / price`，
 * 那边是 `quantity / avg_price`），用访问器适配即可共用，不必改任何一侧的载荷。
 *
 * 这里保留原签名与单测（`__tests__/useBuySharesLinkage.spec.ts`）：
 * 行为逐字不变，测试同时钉住「共用后记一笔没被改坏」。
 * `mode`（2026-11-16 新增）由 BuyForm 按品种给出：基金 fund、股票/ETF/可转债 trade。
 */
export function useBuySharesLinkage(deps: {
  form: SharesLinkageForm;
  navMissing: Ref<boolean>;
  /** 联动方向（默认 fund）；trade = 数量为主量、金额派生 */
  mode?: () => SharesLinkageMode;
}) {
  const { form, navMissing } = deps;
  const linkage = useSharesLinkage({
    navMissing,
    mode: deps.mode,
    fields: {
      amount: () => form.buyAmount,
      setAmount: value => {
        form.buyAmount = value;
      },
      shares: () => form.shares,
      setShares: value => {
        form.shares = value;
      },
      price: () => form.price,
      fee: () => form.fee
    }
  });

  // 净值从「缺失」恢复可用（典型：用户手填成交价）时补算一次金额。
  // 份额可能在缺失期间就由用户填好，那次 shares watch 被 navMissing 挡住没反算金额；
  // 若不补，提交时 buyAmount 会是 0 而份额是 871 —— 金额凭空消失。
  watch(navMissing, (missing, wasMissing) => {
    if (!wasMissing || missing || (deps.mode?.() ?? "fund") !== "fund") return;
    const qty = form.shares;
    const price = form.price;
    if (
      qty != null &&
      qty > 0 &&
      price != null &&
      price > 0 &&
      form.buyAmount == null
    ) {
      form.buyAmount = amountFromShares(qty, price, form.fee);
    }
  });

  return linkage;
}
