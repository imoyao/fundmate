import { describe, expect, it } from "vitest";

import {
  buyOpTypeOf,
  defaultOpOf,
  dividendModeOf,
  formOfOp,
  getFundOpLabel,
  isFundLike,
  isSellLikeOf,
  ledgerKindOf,
  opLabelOf,
  opLayoutOf,
  quickAddFeeConfig,
  resolveOpCode,
  submitOpTypeOf,
  supportedOpsOf
} from "../manualEntryModel";
import type { OpCatalogItem } from "../manualEntryModel";

/**
 * 后端操作目录的缩影（真实字段里这里只需要 code / label / group / manual）。
 * 刻意带一项「manual=true 但本页没有表单」的码（`bond_interest`）与跨组码（`transfer`），
 * 钉住过滤口径。
 */
const STOCK_OPS: OpCatalogItem[] = [
  { code: "buy", label: "买入", group: "primary", manual: true },
  { code: "sell", label: "卖出", group: "primary", manual: true },
  { code: "dividend_cash", label: "现金分红", group: "primary", manual: true },
  {
    code: "dividend_tax",
    label: "红利税补扣",
    group: "secondary",
    manual: true
  },
  {
    code: "split",
    label: "送股 / 拆分 / 份额折算",
    group: "secondary",
    manual: true
  },
  {
    code: "bond_convert",
    label: "可转债转股",
    group: "secondary",
    manual: true
  },
  { code: "bond_redeem", label: "债券兑付", group: "secondary", manual: true },
  {
    code: "bond_interest",
    label: "债券兑息",
    group: "secondary",
    manual: true
  },
  {
    code: "stock_ipo_allot",
    label: "新股中签缴款 / 入账",
    group: "secondary",
    manual: true
  },
  { code: "stock_rights", label: "配股缴款", group: "secondary", manual: true },
  { code: "transfer", label: "转托管", group: "secondary", manual: true },
  { code: "fund_subscribe", label: "基金申购", group: "primary", manual: true },
  { code: "holder_register", label: "股东登记", group: "event", manual: false }
];

const FUND_OPS: OpCatalogItem[] = [
  { code: "dividend_cash", label: "现金分红", group: "primary", manual: true },
  {
    code: "dividend_reinvest",
    label: "红利再投资",
    group: "primary",
    manual: true
  },
  {
    code: "fund_subscribe",
    label: "基金申购 / 认购",
    group: "primary",
    manual: true
  },
  { code: "fund_redeem", label: "基金赎回", group: "primary", manual: true },
  { code: "split", label: "份额折算", group: "secondary", manual: true },
  { code: "transfer", label: "转托管", group: "secondary", manual: true },
  { code: "fund_drip", label: "定投申购", group: "secondary", manual: true },
  { code: "fund_convert", label: "基金转换", group: "secondary", manual: true },
  { code: "buy", label: "买入", group: "primary", manual: true },
  { code: "holder_register", label: "股东登记", group: "event", manual: false }
];

describe("isFundLike / ledgerKindOf", () => {
  it("基金与银行（类现金）共享同一组操作", () => {
    expect(isFundLike("fund")).toBe(true);
    expect(isFundLike("bank")).toBe(true);
    expect(ledgerKindOf("fund")).toBe("fund");
    expect(ledgerKindOf("bank")).toBe("fund");
  });

  it("证券、房产与空值都不算基金组", () => {
    expect(isFundLike("stock")).toBe(false);
    expect(isFundLike("property")).toBe(false);
    expect(isFundLike(null)).toBe(false);
    expect(isFundLike(undefined)).toBe(false);
    expect(ledgerKindOf("property")).toBeNull();
    expect(ledgerKindOf(null)).toBeNull();
  });
});

describe("defaultOpOf：各账户组的默认操作码", () => {
  it("证券是买入，基金 / 银行是申购", () => {
    expect(defaultOpOf("stock")).toBe("buy");
    expect(defaultOpOf("fund")).toBe("fund_subscribe");
    expect(defaultOpOf("bank")).toBe("fund_subscribe");
  });

  it("非证券非基金没有默认码", () => {
    expect(defaultOpOf("property")).toBeNull();
    expect(defaultOpOf(null)).toBeNull();
  });
});

describe("formOfOp：操作码 → 表单派发（不是操作列表）", () => {
  it("证券：buy/sell 各自成表，分红类四个码共用 DividendForm", () => {
    expect(formOfOp("stock", "buy")).toBe("buy");
    expect(formOfOp("stock", "sell")).toBe("sell");
    expect(formOfOp("stock", "dividend_cash")).toBe("dividend");
    expect(formOfOp("stock", "dividend_tax")).toBe("dividend");
    expect(formOfOp("stock", "split")).toBe("split");
    expect(formOfOp("stock", "bond_redeem")).toBe("bond_redeem");
    expect(formOfOp("stock", "bond_convert")).toBe("bond_convert");
    expect(formOfOp("stock", "transfer")).toBe("transfer");
  });

  it("配股缴款 / 新股中签复用 BuyForm（字段与买入同构，op_type 走 buyOpTypeOf）", () => {
    expect(formOfOp("stock", "stock_rights")).toBe("buy");
    expect(formOfOp("stock", "stock_ipo_allot")).toBe("buy");
  });

  it("基金：申购 / 定投落 BuyForm，赎回落 SellForm，转换落 ConversionForm", () => {
    expect(formOfOp("fund", "fund_subscribe")).toBe("buy");
    expect(formOfOp("fund", "fund_drip")).toBe("buy");
    expect(formOfOp("fund", "fund_redeem")).toBe("sell");
    expect(formOfOp("fund", "fund_convert")).toBe("fund_convert");
    expect(formOfOp("fund", "dividend_cash")).toBe("dividend");
    expect(formOfOp("fund", "dividend_reinvest")).toBe("dividend_reinvest");
    expect(formOfOp("fund", "split")).toBe("split");
  });

  it("跨组不成立：证券的 sell 不派给基金，基金的 fund_redeem 不派给证券", () => {
    expect(formOfOp("fund", "sell")).toBeNull();
    expect(formOfOp("stock", "fund_redeem")).toBeNull();
    expect(formOfOp("fund", "buy")).toBeNull();
    expect(formOfOp("bank", "fund_subscribe")).toBe("buy");
    // 三项新码只属证券组
    expect(formOfOp("fund", "stock_rights")).toBeNull();
    expect(formOfOp("fund", "stock_ipo_allot")).toBeNull();
    expect(formOfOp("fund", "dividend_tax")).toBeNull();
    expect(formOfOp("bank", "dividend_tax")).toBeNull();
  });

  it("transfer 在证券与基金账户都派给 VenueTransferForm（M29/P4 放开基金侧）", () => {
    expect(formOfOp("fund", "transfer")).toBe("transfer");
    expect(formOfOp("bank", "transfer")).toBe("transfer");
    expect(formOfOp("stock", "transfer")).toBe("transfer");
  });

  it("未实现表单的码返回 null（bond_interest 仍未接表单）", () => {
    expect(formOfOp("stock", "bond_interest")).toBeNull();
  });

  it("无账户类型 / 无操作码返回 null", () => {
    expect(formOfOp("property", "buy")).toBeNull();
    expect(formOfOp(null, "buy")).toBeNull();
    expect(formOfOp("stock", null)).toBeNull();
  });
});

describe("supportedOpsOf：只留 manual=true 且本页有表单承接的项", () => {
  it("证券过滤掉非 manual 与无表单的码（bond_interest），顺序沿用后端目录", () => {
    const codes = supportedOpsOf("stock", STOCK_OPS).map(o => o.code);
    expect(codes).toEqual([
      "buy",
      "sell",
      "dividend_cash",
      "dividend_tax",
      "split",
      "bond_convert",
      "bond_redeem",
      "stock_ipo_allot",
      "stock_rights",
      "transfer"
    ]);
  });

  it("基金侧排除 sell / buy（基金用 fund_redeem / fund_subscribe），保留 transfer", () => {
    const codes = supportedOpsOf("fund", FUND_OPS).map(o => o.code);
    expect(codes).toEqual([
      "dividend_cash",
      "dividend_reinvest",
      "fund_subscribe",
      "fund_redeem",
      "split",
      "transfer",
      "fund_drip",
      "fund_convert"
    ]);
  });

  it("目录为空（加载中 / 失败）时返回空数组，不崩", () => {
    expect(supportedOpsOf("stock", [])).toEqual([]);
    expect(supportedOpsOf("property", STOCK_OPS)).toEqual([]);
  });
});

describe("opLayoutOf：按后端 group 分主 / 副两组", () => {
  it("证券主组三项，副组按后端顺序", () => {
    const layout = opLayoutOf("stock", STOCK_OPS)!;
    expect(layout.primary.map(o => o.value)).toEqual([
      "buy",
      "sell",
      "dividend_cash"
    ]);
    expect(layout.secondary.map(o => o.value)).toEqual([
      "dividend_tax",
      "split",
      "bond_convert",
      "bond_redeem",
      "stock_ipo_allot",
      "stock_rights",
      "transfer"
    ]);
  });

  it("基金主组四项，副组三项；文案直接来自后端 label", () => {
    const layout = opLayoutOf("fund", FUND_OPS)!;
    expect(layout.primary.map(o => o.value)).toEqual([
      "dividend_cash",
      "dividend_reinvest",
      "fund_subscribe",
      "fund_redeem"
    ]);
    expect(layout.primary.find(o => o.value === "fund_redeem")?.label).toBe(
      "基金赎回"
    );
    expect(layout.secondary.map(o => o.value)).toEqual([
      "split",
      "transfer",
      "fund_drip",
      "fund_convert"
    ]);
  });

  it("两组不重不漏", () => {
    const layout = opLayoutOf("stock", STOCK_OPS)!;
    const all = [...layout.primary, ...layout.secondary].map(o => o.value);
    expect(new Set(all).size).toBe(all.length);
    expect(all).toHaveLength(10);
  });

  it("非证券非基金 / 空目录返回 null，整块不渲染", () => {
    expect(opLayoutOf("property", STOCK_OPS)).toBeNull();
    expect(opLayoutOf(null, STOCK_OPS)).toBeNull();
    expect(opLayoutOf("stock", [])).toBeNull();
  });
});

describe("opLabelOf / getFundOpLabel：中文名与操作切换栏同源", () => {
  it("从后端目录取 label", () => {
    expect(opLabelOf(STOCK_OPS, "bond_redeem")).toBe("债券兑付");
    expect(opLabelOf(STOCK_OPS, "sell")).toBe("卖出");
    expect(opLabelOf(FUND_OPS, "fund_redeem")).toBe("基金赎回");
    expect(opLabelOf(FUND_OPS, "fund_drip")).toBe("定投申购");
  });

  it("目录里没有该码时原样返回，不显示空白", () => {
    expect(opLabelOf(STOCK_OPS, "some_new_op")).toBe("some_new_op");
    expect(getFundOpLabel(STOCK_OPS, "some_new_op")).toBe("some_new_op");
    expect(opLabelOf([], "buy")).toBe("buy");
  });

  it("没有操作码时返回空串（页头不显示上下文）", () => {
    expect(opLabelOf(STOCK_OPS, null)).toBe("");
    expect(opLabelOf(STOCK_OPS, undefined)).toBe("");
  });
});

describe("resolveOpCode：当前码失效就回退", () => {
  it("当前码在可选集里就保留", () => {
    expect(resolveOpCode("stock", STOCK_OPS, "sell")).toBe("sell");
    expect(resolveOpCode("fund", FUND_OPS, "fund_redeem")).toBe("fund_redeem");
  });

  it("不在可选集（如切账户组）就回退该组默认码", () => {
    expect(resolveOpCode("fund", FUND_OPS, "sell")).toBe("fund_subscribe");
    expect(resolveOpCode("stock", STOCK_OPS, "fund_redeem")).toBe("buy");
  });

  it("目录为空（加载中 / 失败）时保留现值，不冲掉预填的操作", () => {
    expect(resolveOpCode("stock", [], "transfer")).toBe("transfer");
    expect(resolveOpCode(null, [], null)).toBeNull();
  });

  it("目录里连默认码都没有时落到第一个可承接的码", () => {
    const onlySell: OpCatalogItem[] = [
      { code: "sell", label: "卖出", group: "primary", manual: true }
    ];
    expect(resolveOpCode("stock", onlySell, "buy")).toBe("sell");
  });
});

describe("isSellLikeOf：卖出类（证券卖出 / 基金赎回）", () => {
  it("证券账户只有 sell 算卖出类", () => {
    expect(isSellLikeOf("stock", "sell")).toBe(true);
    expect(isSellLikeOf("stock", "dividend_cash")).toBe(false);
  });

  it("基金 / 银行只有 fund_redeem 算卖出类", () => {
    expect(isSellLikeOf("fund", "fund_redeem")).toBe(true);
    expect(isSellLikeOf("bank", "fund_redeem")).toBe(true);
    expect(isSellLikeOf("fund", "fund_convert")).toBe(false);
  });

  it("基金组的判定不串到证券组：证券账户下 fund_redeem 不算卖出", () => {
    expect(isSellLikeOf("stock", "fund_redeem")).toBe(false);
  });

  it("未选账户时为 false（账户栏此时不该被过滤）", () => {
    expect(isSellLikeOf(null, "sell")).toBe(false);
  });

  it("兑付**不**算卖出类：它不查当日撮合区间，也不该按可卖持仓过滤账户", () => {
    expect(isSellLikeOf("stock", "bond_redeem")).toBe(false);
  });
});

describe("dividendModeOf：DividendForm 子模式", () => {
  it("按操作码分流", () => {
    expect(dividendModeOf("split")).toBe("split");
    expect(dividendModeOf("dividend_cash")).toBe("dividend");
    expect(dividendModeOf("dividend_reinvest")).toBe("dividend_reinvest");
    expect(dividendModeOf("dividend_tax")).toBe("dividend_tax");
  });

  it("兜底回 dividend", () => {
    expect(dividendModeOf(null)).toBe("dividend");
    expect(dividendModeOf("buy")).toBe("dividend");
  });
});

describe("buyOpTypeOf：BuyForm 实际提交的 op_type", () => {
  it("配股缴款 / 新股中签缴款记自身码（后端按买入执行器落库）", () => {
    expect(buyOpTypeOf("stock_rights")).toBe("stock_rights");
    expect(buyOpTypeOf("stock_ipo_allot")).toBe("stock_ipo_allot");
  });

  it("其余（买入 / 申购 / 定投）一律按买入提交", () => {
    expect(buyOpTypeOf("buy")).toBe("buy");
    expect(buyOpTypeOf("fund_subscribe")).toBe("buy");
    expect(buyOpTypeOf("fund_drip")).toBe("buy");
    expect(buyOpTypeOf(null)).toBe("buy");
  });
});

describe("submitOpTypeOf：确认记账走哪条通道", () => {
  it("现金分红 / 红利再投 / 拆分 / 红利税补扣都归 dividend", () => {
    expect(submitOpTypeOf("stock", "dividend_cash")).toBe("dividend");
    expect(submitOpTypeOf("stock", "dividend_tax")).toBe("dividend");
    expect(submitOpTypeOf("stock", "split")).toBe("dividend");
    expect(submitOpTypeOf("fund", "dividend_reinvest")).toBe("dividend");
  });

  it("证券卖出、基金赎回归 sell", () => {
    expect(submitOpTypeOf("stock", "sell")).toBe("sell");
    expect(submitOpTypeOf("fund", "fund_redeem")).toBe("sell");
  });

  it("债券兑付走独立通道，不混进 sell", () => {
    // 混进 sell 的后果：把「到账净额」当成成交价，利息与代扣税静默丢失
    expect(submitOpTypeOf("stock", "bond_redeem")).toBe("bond_redeem");
  });

  it("买入 / 申购 / 定投 / 配股缴款 / 新股中签归 buy 通道", () => {
    expect(submitOpTypeOf("stock", "buy")).toBe("buy");
    expect(submitOpTypeOf("fund", "fund_subscribe")).toBe("buy");
    expect(submitOpTypeOf("fund", "fund_drip")).toBe("buy");
    expect(submitOpTypeOf("stock", "stock_rights")).toBe("buy");
    expect(submitOpTypeOf("stock", "stock_ipo_allot")).toBe("buy");
  });

  it("转换 / 转股 / 转托管自带提交按钮，不走全局通道（不归 sell）", () => {
    expect(submitOpTypeOf("fund", "fund_convert")).toBe("buy");
    expect(submitOpTypeOf("stock", "bond_convert")).toBe("buy");
    expect(submitOpTypeOf("stock", "transfer")).toBe("buy");
  });
});

describe("quickAddFeeConfig：极简建账的费率初值", () => {
  it("场外基金：申购费 1 折", () => {
    expect(quickAddFeeConfig("fund_platform")).toEqual({
      subscription_discount: 0.1
    });
  });

  it("证券：佣金万 2.5 且免五（min 为 null）", () => {
    expect(quickAddFeeConfig("securities")).toEqual({
      commission: { rate: 0.00025, min: null }
    });
  });

  it("其余渠道不写死费率，交回后端默认值", () => {
    expect(quickAddFeeConfig("other")).toBeUndefined();
    expect(quickAddFeeConfig("")).toBeUndefined();
  });
});
