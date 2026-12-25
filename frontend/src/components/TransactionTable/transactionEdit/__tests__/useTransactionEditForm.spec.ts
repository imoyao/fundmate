/**
 * 编辑交易弹窗联动规则的回归网：确认日期成为可编辑字段后的三条规则。
 *
 * 规则（缺一条就会「改出问题」）：
 * 1. 改交易日期 ⇒ 自动重算确认日（覆盖手改值——联动单向，最后改的交易日说了算）；
 * 2. 手改确认日（QDII / 假期等推算偏差）⇒ **不回写**交易日期，随 payload 独立送出；
 * 3. 保存走 PATCH（updateLedgerTransaction），后端服务层另有「确认日 ≥ 交易日」守卫。
 *
 * 依赖全部 mock：真实 useFundTradeDate 会发网络请求算确认日，单测只关心「联动发生了」。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { nextTick, ref } from "vue";

const mocks = vi.hoisted(() => ({
  updateLedgerTransaction: vi.fn(),
  calcConfirmAndNav: vi.fn(),
  resolveFundNav: vi.fn(),
  confirm: vi.fn()
}));

vi.mock("@/api/ledger", () => ({
  updateLedgerTransaction: (...args: unknown[]) =>
    mocks.updateLedgerTransaction(...args)
}));

// 净值解析（编辑弹窗「重新获取净值」走它）：真实实现会发 HTTP，单测一律 mock
vi.mock("@/api/funds", () => ({
  resolveFundNav: (...args: unknown[]) => mocks.resolveFundNav(...args)
}));

vi.mock("@/composables/useFundTradeDate", () => ({
  useFundTradeDate: () => ({
    navLoading: ref(false),
    confirmDate: ref(""),
    calcConfirmAndNav: (...args: unknown[]) => mocks.calcConfirmAndNav(...args)
  })
}));

vi.mock("@/composables/useSecurityPrice", () => ({
  createStockPriceValidator: () => () => true,
  useSecurityPriceRange: () => ({ priceRange: ref(null) })
}));

vi.mock("@/composables/useUnsavedChangesGuard", () => ({
  useFormDirty: () => ({ isDirty: ref(false), markClean: vi.fn() }),
  useUnsavedChangesGuard: () => ({
    onBeforeClose: vi.fn(),
    requestClose: async (fn: () => void) => fn()
  })
}));

vi.mock("element-plus", () => ({
  ElMessage: { error: vi.fn(), success: vi.fn(), warning: vi.fn() },
  ElMessageBox: {
    confirm: (...args: unknown[]) => mocks.confirm(...args)
  }
}));

vi.mock("@/utils/date", () => ({ disabledTradeDate: vi.fn() }));

import { useTransactionEditForm } from "../useTransactionEditForm";

/** watch 是异步的、联动里还有 await：连 flush 两拍，确保联动体跑完 */
const flush = async () => {
  await nextTick();
  await new Promise(resolve => setTimeout(resolve, 0));
};

const fundTxn = () => ({
  id: 5,
  ledger_id: 1,
  symbol: "000001",
  asset_type: "fund",
  trade_date: "2026-06-03",
  confirm_date: "2026-06-04",
  quantity: 500,
  price: 2,
  amount: 1000,
  fee: 0,
  notes: "追加买入"
});

function setup(transaction: Record<string, unknown>) {
  const ctl = useTransactionEditForm({
    transaction: () => transaction,
    symbol: () => "000001",
    assetTypeOverride: () => "fund",
    onSaved: vi.fn(),
    onClose: vi.fn()
  });
  ctl.formRef.value = { validate: async () => true };
  ctl.initForm();
  return ctl;
}

describe("确认日期编辑联动（trade_date → confirm_date 单向）", () => {
  beforeEach(() => {
    mocks.updateLedgerTransaction.mockReset().mockResolvedValue({ data: {} });
    mocks.calcConfirmAndNav.mockReset();
    mocks.resolveFundNav.mockReset().mockResolvedValue({ data: null });
  });

  it("改交易日期 ⇒ 自动重算确认日（覆盖手改值）", async () => {
    const ctl = setup(fundTxn());
    await flush();
    await flush();

    mocks.calcConfirmAndNav.mockResolvedValue({
      confirmDate: "2026-06-05",
      nav: null
    });
    ctl.form.value.confirm_date = "2026-06-10"; // 用户先手改过
    await flush();
    ctl.form.value.trade_date = "2026-06-04"; // 再改交易日
    await flush();
    await flush();

    expect(mocks.calcConfirmAndNav).toHaveBeenCalled();
    // 联动覆盖手改值：交易日重算说了算（规则 1）
    expect(ctl.form.value.confirm_date).toBe("2026-06-05");
  });

  it("手改确认日 ⇒ 不回写交易日，随 payload 独立送出", async () => {
    const ctl = setup(fundTxn());
    await flush();
    await flush();

    // 模拟 QDII 实际 T+2：只修确认日，不动交易日
    ctl.form.value.confirm_date = "2026-06-10";
    await ctl.handleSave();

    expect(mocks.updateLedgerTransaction).toHaveBeenCalledTimes(1);
    const payload = mocks.updateLedgerTransaction.mock.calls[0][2];
    expect(payload.trade_date).toBe("2026-06-03");
    expect(payload.confirm_date).toBe("2026-06-10");
  });

  it("确认日推算失败 ⇒ 提示可直接手填，保存仍走 PATCH", async () => {
    const ctl = setup(fundTxn());
    await flush();
    await flush();

    mocks.calcConfirmAndNav.mockResolvedValue(null); // 推算失败
    ctl.form.value.trade_date = "2026-06-04";
    await flush();
    await flush();

    expect(ctl.confirmDateHint.value).toContain("推算失败");
    expect(ctl.confirmDateHint.value).toContain("手动填写");

    ctl.form.value.confirm_date = "2026-06-08";
    await ctl.handleSave();
    const payload = mocks.updateLedgerTransaction.mock.calls[0][2];
    expect(payload.confirm_date).toBe("2026-06-08");
  });
});

describe("负值流水的金额不被联动改写", () => {
  const taxTxn = () => ({
    id: 9,
    ledger_id: 1,
    type: "dividend_tax",
    asset_type: "stock",
    trade_date: "2026-07-23",
    confirm_date: "2026-07-23",
    quantity: 0,
    price: 0,
    amount: -3.8,
    fee: 0,
    notes: "股息红利扣税"
  });

  function setupStock(transaction: Record<string, unknown>) {
    const ctl = useTransactionEditForm({
      transaction: () => transaction,
      symbol: () => "SH601899",
      assetTypeOverride: () => "stock",
      onSaved: vi.fn(),
      onClose: vi.fn()
    });
    ctl.initForm();
    return ctl;
  }

  it("红利税打开后仍是负值，且 el-input-number 的 min 放开", async () => {
    const ctl = setupStock(taxTxn());
    await flush();

    expect(ctl.form.value.amount).toBe(-3.8);
    expect(ctl.amountMin.value).toBeUndefined();

    // 用户碰到数量也不能用 数量 × 单价 把扣税额写成 0
    ctl.form.value.quantity = 1;
    await flush();
    expect(ctl.form.value.amount).toBe(-3.8);
  });

  it("普通股票仍按数量 × 单价联动，min 仍为 0", async () => {
    const ctl = setupStock({
      ...taxTxn(),
      type: "sell",
      quantity: 2,
      price: 10,
      amount: 20
    });
    await flush();

    expect(ctl.amountMin.value).toBe(0);
    ctl.form.value.quantity = 3;
    await flush();
    expect(ctl.form.value.amount).toBe(30);
  });
});

describe("基金金额/份额 Last-write-wins 联动", () => {
  beforeEach(() => {
    mocks.calcConfirmAndNav.mockReset();
    mocks.confirm.mockReset().mockResolvedValue(undefined);
    mocks.updateLedgerTransaction.mockReset().mockResolvedValue({ data: {} });
    mocks.resolveFundNav.mockReset().mockResolvedValue({ data: null });
  });

  it("改金额 ⇒ 反算份额（无手续费）", async () => {
    const ctl = setup(fundTxn());
    await flush();
    await flush();
    // 净值 2，金额 1000 → 500 份；改成 1200 → 600 份
    ctl.form.value.amount = 1200;
    await flush();
    await flush();
    expect(ctl.form.value.quantity).toBe(600);
  });

  it("改份额 ⇒ 反算金额（份额权威，不再被永久锁死）", async () => {
    const ctl = setup(fundTxn());
    await flush();
    await flush();
    // 份额改成 700 → 金额 700 × 2 = 1400
    ctl.form.value.quantity = 700;
    await flush();
    await flush();
    expect(ctl.form.value.amount).toBe(1400);
  });

  it("先改份额再改金额 ⇒ 以最后改的金额为准（两边都动不打架）", async () => {
    const ctl = setup(fundTxn());
    await flush();
    await flush();
    ctl.form.value.quantity = 700;
    await flush();
    await flush();
    expect(ctl.form.value.amount).toBe(1400); // 份额权威那一步

    ctl.form.value.amount = 1000; // 用户随后改金额 ⇒ 权威切到金额
    await flush();
    await flush();
    expect(ctl.form.value.quantity).toBe(500); // 份额跟随金额反算，不再停在 700
  });

  it("改手续费 ⇒ 按当前权威侧（金额）重算份额", async () => {
    const ctl = setup({ ...fundTxn(), amount: 1000, fee: 0 });
    await flush();
    await flush();
    // 金额 1000、净值 2、手续费 20 ⇒ 份额 (1000-20)/2 = 490
    ctl.form.value.fee = 20;
    await flush();
    await flush();
    expect(ctl.form.value.quantity).toBe(490);
  });

  it("净值缺失 ⇒ 不联动、不写 0，份额保留", async () => {
    const ctl = setup({ ...fundTxn(), price: 0 });
    await flush();
    await flush();
    ctl.form.value.amount = 1200;
    await flush();
    await flush();
    expect(ctl.form.value.quantity).toBe(500); // 原值不动
  });

  it("保存时金额/份额偏差 > 0.5% ⇒ 弹确认，默认以金额为准改份额", async () => {
    // 构造不自洽：金额 1000、净值 2 ⇒ 应 500 份，但份额填 600（差 20%）
    const ctl = setup({ ...fundTxn(), quantity: 600, amount: 1000 });
    await flush();
    await flush();
    await ctl.handleSave();

    expect(mocks.confirm).toHaveBeenCalled();
    expect(ctl.form.value.quantity).toBe(500); // 默认以金额为准
    expect(mocks.updateLedgerTransaction).toHaveBeenCalledTimes(1);
  });

  it("保存时选「以份额为准」⇒ 金额按份额重算", async () => {
    mocks.confirm.mockRejectedValue("cancel");
    const ctl = setup({ ...fundTxn(), quantity: 600, amount: 1000 });
    await flush();
    await flush();
    await ctl.handleSave();

    expect(ctl.form.value.amount).toBe(1200); // 600 × 2
    expect(mocks.updateLedgerTransaction).toHaveBeenCalledTimes(1);
  });

  it("保存时关闭确认框 ⇒ 不保存", async () => {
    mocks.confirm.mockRejectedValue("close");
    const ctl = setup({ ...fundTxn(), quantity: 600, amount: 1000 });
    await flush();
    await flush();
    await ctl.handleSave();

    expect(mocks.updateLedgerTransaction).not.toHaveBeenCalled();
  });

  it("金额/份额自洽（偏差在 0.5% 内）⇒ 不弹确认直接保存", async () => {
    const ctl = setup(fundTxn()); // 500 × 2 = 1000，自洽
    await flush();
    await flush();
    await ctl.handleSave();

    expect(mocks.confirm).not.toHaveBeenCalled();
    expect(mocks.updateLedgerTransaction).toHaveBeenCalledTimes(1);
  });
});

/**
 * 净值纠正（只读净值的唯一补救入口）。
 *
 * 背景：基金净值不可手改，历史上后端取不到净值时用 1.0 兜底，把 1000 元算成
 * 1000 份（真实约 849 份），用户看得见却改不了。故给「重新获取净值」：按交易日
 * 解析（当日或之前最近一条），显示实际净值日，命中后按当前权威侧重算另一侧。
 */
describe("净值纠正（重新获取净值）", () => {
  beforeEach(() => {
    mocks.calcConfirmAndNav.mockReset();
    mocks.resolveFundNav.mockReset().mockResolvedValue({ data: null });
  });

  it("命中 ⇒ 写入净值并按「金额权威」反算份额", async () => {
    const ctl = setup(fundTxn()); // 500 份 @2 = 1000 元
    await flush();
    mocks.resolveFundNav.mockResolvedValue({
      data: { unit_nav: 2.5, nav_date: "2026-06-03", exact: true, source: "db" }
    });

    await ctl.refreshNav();
    await flush();

    expect(mocks.resolveFundNav).toHaveBeenCalledWith("000001", "2026-06-03");
    expect(ctl.form.value.price).toBe(2.5);
    expect(ctl.form.value.quantity).toBe(400); // 1000 / 2.5
  });

  it("「份额权威」时刷新净值只改金额，不覆盖份额", async () => {
    const ctl = setup(fundTxn());
    await flush();
    ctl.form.value.quantity = 700; // 用户最后改的是份额
    await flush();
    await flush();

    mocks.resolveFundNav.mockResolvedValue({
      data: { unit_nav: 5, nav_date: "2026-06-03", exact: true, source: "db" }
    });
    await ctl.refreshNav();
    await flush();

    expect(ctl.form.value.quantity).toBe(700);
    expect(ctl.form.value.amount).toBe(3500); // 700 × 5
  });

  it("取不到净值（data:null）⇒ 一个字段都不动", async () => {
    const ctl = setup(fundTxn());
    await flush();
    const before = { ...ctl.form.value };

    mocks.resolveFundNav.mockResolvedValue({ data: null });
    await ctl.refreshNav();
    await flush();

    expect(ctl.form.value).toEqual(before);
    expect(ctl.navResolution.value).toBeNull();
  });

  it("净值日 ≠ 交易日 ⇒ 明确提示净值取自哪一天", async () => {
    const ctl = setup(fundTxn());
    await flush();

    mocks.resolveFundNav.mockResolvedValue({
      data: {
        unit_nav: 1.1761,
        nav_date: "2020-05-08",
        exact: false,
        source: "remote"
      }
    });
    await ctl.refreshNav();
    await flush();

    expect(ctl.navHint.value).toContain("2020-05-08");
    expect(ctl.navHint.value).toContain("该日无净值");
  });

  it("打开弹窗：净值缺失才自动取一次；已有净值不自动改写", async () => {
    const empty = setup({ ...fundTxn(), price: 0 });
    await flush();
    expect(mocks.resolveFundNav).toHaveBeenCalledTimes(1);

    mocks.resolveFundNav.mockClear();
    setup(fundTxn()); // 已有净值 2.0
    await flush();
    expect(mocks.resolveFundNav).not.toHaveBeenCalled();
    expect(empty.form.value.price).toBe(0); // data:null ⇒ 原值保留
  });

  it("净值日与交易日一致 ⇒ 不显示提示", async () => {
    const ctl = setup(fundTxn());
    await flush();
    mocks.resolveFundNav.mockResolvedValue({
      data: { unit_nav: 2.5, nav_date: "2026-06-03", exact: true, source: "db" }
    });
    await ctl.refreshNav();
    await flush();
    expect(ctl.navHint.value).toBe("");
  });
});

/**
 * 分红方式（现金 ↔ 红利再投资）。
 *
 * 关键约束：分红行不把 quantity / price 写回（再投条款在配对 buy 上），
 * 现金模式只有用户真的切换过才传 dividend_mode（避免缓存缺字段时误删配对）。
 */
describe("分红方式编辑", () => {
  const dividendTxn = () => ({
    id: 9,
    ledger_id: 1,
    position_id: 1341,
    symbol: "013142",
    asset_type: "fund",
    txn_type: "dividend",
    trade_date: "2023-12-20",
    confirm_date: "2023-12-20",
    quantity: 707.79,
    price: 1.679,
    amount: 1188.38,
    fee: 0,
    notes: "现金分红",
    dividend_mode: "cash"
  });

  beforeEach(() => {
    mocks.updateLedgerTransaction.mockReset().mockResolvedValue({ data: {} });
    mocks.resolveFundNav.mockReset().mockResolvedValue({ data: null });
    mocks.confirm.mockReset();
  });

  it("现金分红保存不写 quantity / price，也不传 mode（未改方式）", async () => {
    const ctl = setup(dividendTxn());
    await flush();
    await flush();
    await ctl.handleSave();

    const payload = mocks.updateLedgerTransaction.mock.calls[0][2];
    expect(payload.amount).toBe(1188.38);
    expect(payload).not.toHaveProperty("quantity");
    expect(payload).not.toHaveProperty("price");
    expect(payload).not.toHaveProperty("dividend_mode");
  });

  it("切到再投 ⇒ 保存带 mode + 净值 + 份额", async () => {
    mocks.confirm.mockResolvedValue(undefined);
    const ctl = setup(dividendTxn());
    await flush();
    await flush();
    await ctl.onDividendModeChange("reinvest");
    await flush();
    await flush();
    await ctl.handleSave();

    const payload = mocks.updateLedgerTransaction.mock.calls[0][2];
    expect(payload.dividend_mode).toBe("reinvest");
    expect(payload.reinvest_nav).toBe(1.679);
    expect(payload.reinvest_shares).toBeCloseTo(707.79, 2);
    expect(payload).not.toHaveProperty("quantity");
  });

  it("取消切换 ⇒ 方式不变、不传 mode", async () => {
    mocks.confirm.mockRejectedValue("cancel");
    const ctl = setup(dividendTxn());
    await flush();
    await flush();
    await ctl.onDividendModeChange("reinvest");

    expect(ctl.form.value.dividend_mode).toBe("cash");
    await ctl.handleSave();
    const payload = mocks.updateLedgerTransaction.mock.calls[0][2];
    expect(payload).not.toHaveProperty("dividend_mode");
  });
});
