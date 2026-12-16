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
  calcConfirmAndNav: vi.fn()
}));

vi.mock("@/api/ledger", () => ({
  updateLedgerTransaction: (...args: unknown[]) =>
    mocks.updateLedgerTransaction(...args)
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
  ElMessage: { error: vi.fn(), success: vi.fn() }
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
