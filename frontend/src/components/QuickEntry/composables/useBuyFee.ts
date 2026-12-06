import { ref, watch, type ComputedRef, type Ref } from "vue";
import type { LedgerItem } from "@/api/ledger";
import { DEFAULT_SUB_RATE } from "@/utils/trading";
import type { SecurityOption } from "./useSecuritySearch";

/** 账户 fee_config 的形状（后端 JSON：申购折扣 / 佣金费率与最低） */
export interface FeeConfig {
  subscription_discount?: number;
  commission?: { rate: number; min: number | null };
}

/** 手续费输入模式：金额（元）或费率（%）——两种模式共用同一个 form.fee */
export type FeeMode = "amount" | "rate";

export function parseFeeConfig(raw: unknown): FeeConfig | null {
  if (!raw) return null;
  try {
    return typeof raw === "string"
      ? (JSON.parse(raw) as FeeConfig)
      : (raw as FeeConfig);
  } catch {
    return null;
  }
}

/** 折扣档位：与份额档位同语言（SegmentedControl），值是折扣系数本身 */
export const FEE_DISCOUNT_OPTIONS = [
  { label: "原价", value: 1 },
  { label: "1折", value: 0.1 },
  { label: "0.1折", value: 0.01 },
  { label: "免申购费", value: 0 }
];

/**
 * 金额 ⇄ 费率换算：金额模式存元、费率模式存百分比（%）。
 * 金额算不出来（未填金额 / 手续费为 0）时返回 undefined —— 与旧行为一致：
 * 切模式时清空输入，而不是留个 0 让用户以为已经算过。
 */
export function convertFeeValue(
  targetMode: FeeMode,
  fee: number | undefined,
  amount: number
): number | undefined {
  if (amount > 0 && fee && fee > 0) {
    return targetMode === "rate"
      ? parseFloat(((fee / amount) * 100).toFixed(4))
      : parseFloat((amount * (fee / 100)).toFixed(2));
  }
  return undefined;
}

/** 快捷折扣档位 → 手续费（按当前模式返回元或百分比） */
export function feeFromDiscount(input: {
  subscriptionRate: number;
  discount: number;
  amount: number;
  mode: FeeMode;
}): number {
  const rate = input.subscriptionRate * input.discount;
  return input.mode === "rate"
    ? parseFloat((rate * 100).toFixed(4))
    : parseFloat((input.amount * rate).toFixed(2));
}

interface BuyFeeForm {
  fee: number | undefined;
  buyAmount: number | undefined;
}

/**
 * 买入手续费：账户预设 + 模式切换 + 折扣档位。
 *
 * 全表单只有 form.fee 一个真源（历史教训：曾另设 feeRateValue，两套状态互不同步，
 * 导致「切到费率模式改数字、金额模式算出 0」）。所有写入都落在 form.fee 上。
 */
export function useBuyFee(deps: {
  form: BuyFeeForm;
  currentLedger: ComputedRef<LedgerItem | null>;
  selectedSecurityOption: Ref<SecurityOption | null>;
}) {
  const feeMode = ref<FeeMode>("amount");
  /** 基金手续费折扣（账户 preset 可覆盖） */
  const fundFeeDiscount = ref(0.1);
  /** 用户是否已手动接管手续费：接管后金额变化不再覆盖 */
  const feeManuallyEdited = ref(false);
  /** 程序写入 form.fee 时，不让上面的监听把它误判成用户输入 */
  let writingPreset = false;

  // v-model:fee 仍以 form.fee 为唯一真源；同步监听用于区分「用户敲进输入框」
  // 与「预设/换算程序写入」，只有前者才算用户接管。
  watch(
    () => deps.form.fee,
    () => {
      if (!writingPreset) feeManuallyEdited.value = true;
    },
    { flush: "sync" }
  );

  function setFee(value: number | undefined) {
    writingPreset = true;
    deps.form.fee = value;
    writingPreset = false;
  }

  function isFundPresetContext() {
    const ledgerType = deps.currentLedger.value?.ledger_type;
    return (
      deps.selectedSecurityOption.value?.type === "fund" &&
      (ledgerType === "fund" || ledgerType === "bank")
    );
  }

  /** 按当前账户/标的/模式算预设值：金额模式返回元，费率模式返回百分比 */
  function calculatePresetFee(): number | undefined {
    const ledger = deps.currentLedger.value;
    if (!ledger) return 0;
    const config = parseFeeConfig(ledger.fee_config);
    const safeAmount = deps.form.buyAmount || 0;
    if (ledger.ledger_type === "stock") {
      return safeAmount * (config?.commission?.rate ?? 0.00025);
    }
    if (ledger.ledger_type === "fund" || ledger.ledger_type === "bank") {
      fundFeeDiscount.value = config?.subscription_discount ?? 0.1;
      const fundRate =
        deps.selectedSecurityOption.value?.subscription_rate ??
        DEFAULT_SUB_RATE;
      const rate = fundRate * fundFeeDiscount.value;
      return feeMode.value === "rate"
        ? parseFloat((rate * 100).toFixed(4))
        : safeAmount * rate;
    }
    return 0;
  }

  /** 账户/标的切换或「重记一笔」预填：换了预设上下文，重新接管手续费 */
  function applyFeePreset() {
    // 股票 / ETF 只有「实收金额」一种输入口径（BuyFeeField 的 simple 模式）。
    // 从基金切过来时 feeMode 会残留 rate，留着会让元被当成百分比再换算一次。
    if (deps.selectedSecurityOption.value?.type !== "fund") {
      feeMode.value = "amount";
    }
    feeManuallyEdited.value = false;
    setFee(calculatePresetFee());
  }

  // 品种口径一变（场内 ETF → 场外 fund 的申购、换标的、清空）就重算一次预设：
  // 场所切换不经过「选标的」那条路，少了这一条，etf 的佣金模式会漂到申购口径上
  // （金额不会记错——`buildBuyPayload` 按 type 收口——但输入框显示的口径会撒谎）。
  watch(
    () => deps.selectedSecurityOption.value?.type,
    type => {
      if (!type) return;
      applyFeePreset();
    }
  );

  // 原逻辑只在账户/标的切换时算一次；正常顺序是先选基金再填金额，
  // 于是那次按 0 元算出 0，之后填金额也不会重算。金额变化后刷新预设，
  // 但用户已手动改过的值必须保留。
  watch(
    () => deps.form.buyAmount,
    () => {
      if (feeManuallyEdited.value || !isFundPresetContext()) return;
      setFee(calculatePresetFee());
    }
  );

  function onFeeModeChange() {
    setFee(
      convertFeeValue(feeMode.value, deps.form.fee, deps.form.buyAmount || 0)
    );
  }

  function onFundFeeDiscountChange() {
    // 选折扣等于重新接受预设，之后金额变化可继续自动刷新
    feeManuallyEdited.value = false;
    setFee(
      feeFromDiscount({
        subscriptionRate:
          deps.selectedSecurityOption.value?.subscription_rate ??
          DEFAULT_SUB_RATE,
        discount: fundFeeDiscount.value,
        amount: deps.form.buyAmount || 0,
        mode: feeMode.value
      })
    );
  }

  return {
    feeMode,
    fundFeeDiscount,
    FEE_DISCOUNT_OPTIONS,
    applyFeePreset,
    onFeeModeChange,
    onFundFeeDiscountChange
  };
}
