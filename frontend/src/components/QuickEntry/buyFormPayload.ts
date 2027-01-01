import type { PositionCreate } from "@/api/types";
import type { FeeMode } from "./composables/useBuyFee";

/**
 * 买入表单提交的 `op_type`：默认买入；`stock_rights`（配股缴款）/`stock_ipo_allot`
 * （新股中签缴款）**复用买入执行器**，但落库要记成自己的操作码（后端 `BUY_ALIAS_OPS`）。
 * 字段口径与买入完全一致（symbol/quantity/avg_price/trade_date/ledger_id…）。
 */
export type BuyOpType = "buy" | "stock_rights" | "stock_ipo_allot";

/** 买入提交载荷：PositionCreate + 三个一直随 body 发送、但未在后端模型声明的兼容字段 */
export interface BuyPositionPayload extends PositionCreate {
  /** 买入金额（元）：后端按 amount 与 fee 反推份额，历史字段 */
  amount?: number;
  /** 配置目标（longterm 等），后端按需消费 */
  allocation?: string | null;
  /** 15:00 后下单标记，后端据此顺延净值日 */
  isAfter15?: boolean;
  /** 来源定投计划（#2138，仅买入） */
  plan_id?: number | null;
  /** 透传进流水 extra 的语义标记（如定投 reason='drip'） */
  extra?: Record<string, unknown>;
}

export interface BuyPayloadForm {
  symbol: string;
  name: string;
  market: string;
  type: string;
  ledger_id: number | null;
  price: number | undefined;
  buyAmount: number | undefined;
  fee: number | undefined;
  currency: string;
  trade_date: string;
  notes: string;
  allocation: string;
  isAfter15: boolean;
  plan_id?: number | undefined;
}

/**
 * 组装买入 body（#980 从 BuyForm.handleSubmit 抽出，纯函数可单测）。
 *
 * 三个口径点，拆出来才容易被测住：
 * 1. 确认日：基金取净值链路的 confirmDate（空串视同缺失 → null，后端自行按 T+1 算），
 *    股票/ETF 直接等于交易日；
 * 2. 手续费：费率模式下用户填的是百分比，必须换算成元再提交；
 * 3. 净值缺失先记账三件套：nav_pending + nav_date + shares_manual。
 *    nav_date 优先取 actualNavDate（15:00 后下单顺延一天），缺省回退 trade_date；
 *    份额手填过（quantity > 0）才标 shares_manual —— 回填时只校正净值不覆盖份额。
 */
export function buildBuyPayload(input: {
  form: BuyPayloadForm;
  accountName: string;
  quantity: number;
  /** 净值链路的确认日（useFundTradeDate.confirmDate） */
  confirmDate: string;
  navPending: boolean;
  /** 净值链路的实际净值日（useFundTradeDate.actualNavDate） */
  navDate: string;
  feeMode: FeeMode;
  /** 落库操作码（默认 buy；配股缴款 / 新股中签记自身码，见 BuyOpType） */
  opType?: BuyOpType;
  /** 透传进流水 extra 的语义标记（如定投 reason='drip'） */
  extra?: Record<string, unknown>;
}): BuyPositionPayload {
  const { form } = input;
  // 记金额、但不记份额/净值的品类：投顾组合（D70 / #2740）与银行理财（D121 / #931）。
  // 必须**显式**发 valuation_mode='balance' —— 后端对这两类 + nav 直接报错，
  // 那种形态不会失败在写入，而是失败在之后：市值恒 0、详情页照常渲染一张 0 元卡。
  const isPortfolio = form.type === "portfolio";
  const isBalanceOnly = isPortfolio || form.type === "bank_wealth";

  const confirm_date =
    form.type === "fund"
      ? input.confirmDate && input.confirmDate.trim() !== ""
        ? input.confirmDate
        : null
      : form.trade_date;

  // 统一计算实际手续费，确保传给后端的是金额（元）。
  // 只有基金有「费率」口径（股票/ETF 是 simple 输入，只填实收金额）。
  // 若 feeMode 残留 rate（先在基金表单切到费率、再换标的成股票），照 rate
  // 换算会把 5 元当成 5% —— 直接记错账，所以这里按品种收口。
  let fee = form.fee || 0;
  if (input.feeMode === "rate" && form.type === "fund") {
    fee = (form.buyAmount || 0) * (form.fee / 100);
  }

  return {
    symbol: form.symbol,
    name: form.name,
    op_type: input.opType ?? "buy",
    // 银行理财无市场归属（core/venues 的 NO_VENUE），空串要原样传：
    // 回退成 CN_A 会让它看起来像一只 A 股。portfolio 仍按既有行为回退 CN_A——
    // 那是 #2740 已上线的写入形态，本 PR 不为「顺手的对称」改它。
    market:
      form.type === "bank_wealth" ? form.market || "" : form.market || "CN_A",
    type: form.type,
    ledger_id: form.ledger_id,
    account_name: input.accountName,
    quantity: isBalanceOnly ? 0 : input.quantity,
    avg_price: isBalanceOnly ? 0 : form.price || 0,
    amount: form.buyAmount || 0,
    currency: form.currency,
    trade_date: form.trade_date,
    confirm_date,
    // 投顾组合的申购费不适用（收的是投顾服务费，且在组合侧扣），手续费一律 0：
    // 表单里手续费字段对组合是隐藏的，`applyFeePreset` 仍会按账户申购费率算出
    // 一个用户看不见的数字，若不在这里归零就会静默记进流水。
    // 银行理财同理不展示手续费字段（无申购费），但这里不强制归零：
    // 它没有「组合侧扣费」的语义，若将来支持申赎费，用户填多少就记多少。
    fee: isPortfolio ? 0 : fee,
    notes: form.notes,
    allocation: form.allocation,
    isAfter15: form.isAfter15,
    // 场外申购（转托管设计 §4）：身份决定价格口径——裸码 + fund 即「按净值成交」。
    // price_basis 必须显式带：后端缺省给 market，而净值价天然在撮合区间之外
    // （LOF 溢价套利成功时申购净值低于当日最低价），区间/整手校验都按它分流。
    // 判据用裸码而不是 otc 标记：重记一笔的快照回填不经过开关，裸码照样成立。
    ...(isOtcNavPurchase(form)
      ? { venue: "OTC" as const, price_basis: "nav" as const }
      : {}),
    ...(isBalanceOnly ? { valuation_mode: "balance" as const } : {}),
    ...(form.plan_id ? { plan_id: form.plan_id } : {}),
    ...(input.extra ? { extra: input.extra } : {}),
    ...(input.navPending
      ? {
          nav_pending: true,
          nav_date: input.navDate || form.trade_date,
          shares_manual: input.quantity > 0
        }
      : {})
  };
}

/** 场外申购判据：基金 + 裸码（无 SH/SZ/BJ 前缀）。场内 LOF 场内买入仍走撮合价。 */
function isOtcNavPurchase(form: BuyPayloadForm): boolean {
  return form.type === "fund" && !/^(SH|SZ|BJ)/.test(form.symbol);
}
