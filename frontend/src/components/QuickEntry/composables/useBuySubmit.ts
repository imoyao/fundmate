import type { Ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import type { FormInstance, FormRules } from "element-plus";
import { usePositionSubmit } from "@/composables/usePositionSubmit";
import {
  checkPriceInRange,
  createStockPriceValidator,
  type useSecurityPriceRange
} from "@/composables/useSecurityPrice";
import { buildBuyPayload } from "../buyFormPayload";
import type { BuyOpType, BuyPositionPayload } from "../buyFormPayload";
import type { BuyQuantityMeta } from "../buyQuantityMeta";
import {
  buildBuySnapshot,
  isSameAsLastSubmitted,
  loadBuyLastSubmitted,
  saveBuyLastSubmitted,
  type BuyLastSubmitted
} from "../buyLastSubmitted";
import { bumpRecentLedger } from "../buyRecentLedgers";
import type { SecurityOption } from "./useSecuritySearch";
import type { FeeMode } from "./useBuyFee";

type StockPriceRange = ReturnType<typeof useSecurityPriceRange>["priceRange"];

/**
 * 防呆：与上次提交完全一致时弹确认，避免同一笔记两遍（#2305）。
 * 比对口径见 isSameAsLastSubmitted（只比 6 个「同一笔」判据）。
 */
async function confirmSameAsLastSubmitted(
  current: BuyLastSubmitted
): Promise<boolean> {
  const last = loadBuyLastSubmitted();
  if (!last || !isSameAsLastSubmitted(last, current)) return true;
  return new Promise<boolean>(resolve => {
    ElMessageBox.confirm(
      "当前记录与上次提交完全相同，确认要重复记录吗？",
      "重复记录确认",
      {
        confirmButtonText: "继续记录",
        cancelButtonText: "取消",
        type: "warning",
        distinguishCancelAndClose: true
      }
    )
      .then(() => resolve(true))
      .catch(() => resolve(false));
  });
}

interface BuySubmitForm {
  ledger_id: number | null;
  symbol: string;
  name: string;
  market: string;
  type: string;
  price: number | undefined;
  buyAmount: number | undefined;
  shares: number | undefined;
  fee: number | undefined;
  currency: string;
  trade_date: string;
  notes: string;
  allocation: string;
  isAfter15: boolean;
}

/**
 * 买入表单的校验规则 + 提交编排（#980 从 BuyForm 拆出）。
 *
 * 校验口径两个易错点都在这里：
 * 1. 份额：净值缺失（navMissing）时允许留空 —— 后端按金额与最近净值占位建仓、标
 *    pending_nav，官方净值到位后回填；其余情况必填。
 * 2. 价格：股票走 useSecurityPrice 的区间校验（#948），基金不校验。
 *
 * 提交链路本身不碰 UI 广播：成功回调交给调用方（父组件 emit submit-success）。
 */
export function useBuySubmit(deps: {
  form: BuySubmitForm;
  formRef: Ref<FormInstance | undefined>;
  selectedSecurityOption: Ref<SecurityOption | null>;
  stockPriceRange: StockPriceRange;
  navMissing: Ref<boolean>;
  /** 数量/金额的品种口径（标签、金额是否派生）——见 buyQuantityMeta */
  quantityMeta: Ref<BuyQuantityMeta>;
  /** 账户名（提交时读取，账户可能在填单过程中被切换） */
  getAccountName: () => string;
  confirmDate: Ref<string>;
  actualNavDate: Ref<string>;
  feeMode: Ref<FeeMode>;
  /** 当前提交的操作码（默认 buy）；配股缴款 / 新股中签复用本表单但记自身码 */
  getOpType?: () => BuyOpType;
  /** 透传流水 extra 的语义标记（如定投 reason='drip'） */
  extra?: Record<string, unknown>;
  onSuccess: () => void;
}) {
  const { form } = deps;
  const opType = () => deps.getOpType?.() ?? "buy";
  /**
   * 是否做当日撮合区间校验（#948）。区间是「买入/卖出撮合价」的口径：
   * 配股缴款 / 新股中签的价是发行价（通常低于上市后区间，中签甚至在上市前无区间），
   * 拿区间去拦会把这两种正当操作卡死，故只对 buy 生效（与后端
   * `PRICE_RANGE_OP_TYPES` 同口径）。
   */
  const priceRangeChecked = () =>
    deps.selectedSecurityOption.value?.type === "stock" && opType() === "buy";

  const rules: FormRules = {
    ledger_id: [{ required: true, message: "请选择账户", trigger: "change" }],
    symbol: [{ required: true, message: "请选择买入产品", trigger: "change" }],
    trade_date: [{ required: true, message: "请选择日期", trigger: "change" }],
    buyAmount: [
      {
        validator: (
          _rule: unknown,
          value: unknown,
          callback: (err?: Error) => void
        ) => {
          // 股票/ETF/可转债：金额由「数量 × 价格 + 手续费」派生且输入框只读。
          // 空值等于「还没填成交数量」，在金额上报错会误导（下方数量规则才给准话）。
          if (deps.quantityMeta.value.amountDerived) {
            callback();
            return;
          }
          if (value === undefined || value === null || value === "") {
            callback(new Error("请输入买入金额"));
            return;
          }
          callback();
        },
        trigger: "blur"
      }
    ],
    shares: [
      {
        validator: (
          _rule: unknown,
          value: unknown,
          callback: (err?: Error) => void
        ) => {
          // 投顾组合（D70）：没有份额概念，校验必须放行，否则用户永远提交不了
          if (deps.quantityMeta.value.mode === "none") {
            callback();
            return;
          }
          // 净值缺失先记账：份额允许留空（后端按金额/占位价暂算，官方净值到位后回填）
          if (
            deps.navMissing.value &&
            (value === undefined || value === null)
          ) {
            callback();
            return;
          }
          if (value === undefined || value === null || value === "") {
            callback(new Error(`${deps.quantityMeta.value.label}不能为空`));
            return;
          }
          callback();
        },
        trigger: ["blur", "change"]
      }
    ],
    allocation: [
      { required: true, message: "请选择配置目标", trigger: "change" }
    ],
    price: [
      {
        validator: createStockPriceValidator(
          () => deps.stockPriceRange.value,
          priceRangeChecked
        ),
        trigger: ["blur", "change"]
      }
    ]
  };

  async function handleSubmit(): Promise<void> {
    const valid = await deps.formRef.value?.validate().catch(() => false);
    if (!valid) return;
    // 净值缺失先记账：份额允许留空/为 0，后端按最近净值占位建仓、标 pending_nav，
    // 官方净值落库后由 nav_backfill 回填份额与成本
    const navPending = form.type === "fund" && deps.navMissing.value;
    const quantity = form.shares ?? 0;
    // 投顾组合没有份额（D70 / #2740）：它的校验是「金额 > 0」，由 buildBuyPayload
    // 传 quantity=0 + valuation_mode='balance'，后端只校验 amount。
    if (
      !navPending &&
      deps.quantityMeta.value.mode !== "none" &&
      quantity <= 0
    ) {
      ElMessage.error(`${deps.quantityMeta.value.label}必须大于0`);
      return;
    }
    // 非基金：金额由「数量 × 成交价 + 手续费」派生，价格缺失（ETF/可转债没有
    // 收盘价回填）就算不出来。在金额上不可能给出提示（输入框只读），故在此点明。
    if (
      deps.quantityMeta.value.amountDerived &&
      (form.buyAmount === undefined || form.buyAmount <= 0)
    ) {
      ElMessage.error("请先填成交价格，买入金额由成交数量 × 成交价格自动算出");
      return;
    }

    // 股票价格区间校验（#948）：统一走 useSecurityPrice.checkPriceInRange
    const priceErr = checkPriceInRange(
      form.price ?? 0,
      deps.stockPriceRange.value,
      priceRangeChecked()
    );
    if (priceErr) {
      ElMessage.error(priceErr);
      return;
    }

    const snapshot = buildBuySnapshot(form);
    const body = buildBuyPayload({
      form,
      accountName: deps.getAccountName(),
      quantity,
      confirmDate: deps.confirmDate.value ?? "",
      navPending,
      navDate: deps.actualNavDate.value ?? "",
      feeMode: deps.feeMode.value,
      opType: opType(),
      extra: deps.extra
    });

    // 统一提交层（#933）：防抖/错误信封/成功广播单点维护，表单只组装 body
    const { submitPosition } = usePositionSubmit();

    // 防呆：若与上次提交完全一致，先确认是否重复记录（#2305）
    if (!(await confirmSameAsLastSubmitted(snapshot))) return;

    const ok = await submitPosition(body);
    if (ok) {
      saveBuyLastSubmitted(snapshot);
      if (form.ledger_id) bumpRecentLedger(form.ledger_id);
      deps.onSuccess();
    }
  }

  /**
   * 预览用载荷：只组装，不做校验、不提交。
   *
   * 「算不出数」时返回 null（还没选标的 / 份额与金额都缺），预览条据此显示
   * 待填写而不是送一份半成品去换 400。真正的校验（超卖、价格超区间）由预览接口
   * 用同一份写路径回答，这里不写第二套判断。
   */
  function buildPreviewPayload(): BuyPositionPayload | null {
    if (!form.symbol || !form.trade_date) return null;
    const quantity = form.shares ?? 0;
    const navPending = form.type === "fund" && deps.navMissing.value;
    const mode = deps.quantityMeta.value.mode;
    if (mode === "none") {
      if (!(form.buyAmount && form.buyAmount > 0)) return null;
    } else if (!navPending && quantity <= 0) {
      return null;
    }
    return buildBuyPayload({
      form,
      accountName: deps.getAccountName(),
      quantity,
      confirmDate: deps.confirmDate.value ?? "",
      navPending,
      navDate: deps.actualNavDate.value ?? "",
      feeMode: deps.feeMode.value,
      opType: opType(),
      extra: deps.extra
    });
  }

  return { rules, handleSubmit, buildPreviewPayload };
}
