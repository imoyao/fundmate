import { beforeEach, describe, expect, it, vi } from "vitest";
import { useImportWizard } from "../useImportWizard";
import type { OcrTxnRow } from "@/api/ocr";

/**
 * 导入链路的账户归属（账本）必须一路带到 confirm。
 *
 * 回归背景：AI 识别通道（`onAiRowsFound`）只补了 `account_name`，没补 `ledger_id`；
 * 而 `POST /api/importers/confirm/` 只回传行、不带账户上下文，后端按
 * `row['ledger_id']` 落库（orchestrator_commit.py:160）——缺了就整批被
 * `ledger_guard` 判成「缺少目标账本」全部跳过，即使用户在第 0 步已经选好账户。
 *
 * 被测不变量：
 * 1. AI 识别行进入预览时带上所选账户的 ledger_id；
 * 2. confirm 载荷里每一行都有 ledger_id（历史草稿 / 早期行缺字段时按所选账户兜底）；
 * 3. 行上已有的 ledger_id 不被覆盖（明细行可能属于别的账户）。
 */

const mocks = vi.hoisted(() => ({
  saveDraft: vi.fn(),
  getDraftWithSet: vi.fn(),
  discardDraft: vi.fn(),
  confirmImportApi: vi.fn(),
  runReconciliation: vi.fn(),
  getLedgers: vi.fn(),
  routerPush: vi.fn()
}));

vi.mock("vue-router", () => ({
  useRouter: () => ({ push: mocks.routerPush }),
  useRoute: () => ({ query: {} })
}));

vi.mock("element-plus", () => ({
  ElMessage: {
    success: vi.fn(),
    warning: vi.fn(),
    error: vi.fn(),
    info: vi.fn()
  },
  ElMessageBox: { confirm: vi.fn() }
}));

vi.mock("@/composables/useReconDraft", () => ({
  useReconDraft: () => ({
    saveDraft: mocks.saveDraft,
    getDraftWithSet: mocks.getDraftWithSet,
    discardDraft: mocks.discardDraft,
    migrateLegacyDrafts: vi.fn().mockResolvedValue(undefined)
  })
}));

vi.mock("@/composables/useNavCache", () => ({
  navCache: { getNavs: vi.fn() }
}));

vi.mock("@/api/importer", () => ({
  parseFile: vi.fn(),
  confirmImport: mocks.confirmImportApi
}));

vi.mock("@/api/reconciliation", () => ({
  runReconciliation: mocks.runReconciliation
}));

vi.mock("@/api/ledger", () => ({
  getLedgers: mocks.getLedgers,
  createLedger: vi.fn(),
  updateLedger: vi.fn(),
  getSalesInstitutions: vi.fn()
}));

const ACCOUNT = {
  id: 7,
  name: "天天基金",
  ledger_type: "fund",
  default_allocation: "longterm"
};

/** AI 识别行（后端 txn_import 预览行契约） */
function ocrRow(patch: Partial<OcrTxnRow> = {}): OcrTxnRow {
  return {
    symbol: "005827",
    name: "易方达蓝筹精选混合",
    type: "fund",
    display_type: "混合型",
    op_type: "buy",
    op_type_label: "买入",
    quantity: 100,
    price: 1.5,
    amount: 150,
    fee: 0,
    trade_date: "2026-03-12",
    import_hash: "ocr-ledger-test",
    source: "ai_txn",
    is_duplicate: false,
    error: null,
    warnings: [],
    ...patch
  };
}

function makeRow(overrides: Record<string, unknown> = {}) {
  return {
    symbol: "005827",
    name: "易方达蓝筹精选混合",
    op_type: "buy",
    trade_date: "2026-03-12",
    quantity: 100,
    price: 1.5,
    amount: 150,
    type: "fund",
    ...overrides
  };
}

function mountWizard() {
  const w = useImportWizard();
  w.ledgers.value.push(ACCOUNT as never);
  w.selectedLedgerId.value = ACCOUNT.id;
  return w;
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.saveDraft.mockResolvedValue(undefined);
  mocks.getDraftWithSet.mockResolvedValue(null);
  mocks.discardDraft.mockResolvedValue(undefined);
  mocks.runReconciliation.mockResolvedValue(undefined);
  mocks.getLedgers.mockResolvedValue([]);
  mocks.confirmImportApi.mockResolvedValue({
    data: { imported: 1, skipped: 0 }
  });
});

describe("AI 识别通道：账本归属随行进入预览", () => {
  it("识别行没带 ledger_id 时按第 0 步所选账户补上", () => {
    const w = mountWizard();

    w.onAiRowsFound([ocrRow()]);

    expect(w.previewData.value[0].ledger_id).toBe(ACCOUNT.id);
    expect(w.previewData.value[0].account_name).toBe(ACCOUNT.name);
  });

  it("后端已带 ledger_id 的行原样保留（不被 UI 选择覆盖）", () => {
    const w = mountWizard();

    w.onAiRowsFound([ocrRow({ ledger_id: 99 })]);

    expect(w.previewData.value[0].ledger_id).toBe(99);
  });
});

describe("confirm 载荷：每行都带 ledger_id", () => {
  it("历史行缺 ledger_id（旧草稿）→ 按所选账户兜底，不再整批被判缺少账本", async () => {
    const w = mountWizard();
    w.previewData.value = w.addRowKeys([makeRow()]);
    w.selectAllValid();

    await w.confirmImport();

    const payload = mocks.confirmImportApi.mock.calls[0][0] as Array<
      Record<string, unknown>
    >;
    expect(payload).toHaveLength(1);
    expect(payload[0].ledger_id).toBe(ACCOUNT.id);
    expect(payload[0].account_name).toBe(ACCOUNT.name);
  });

  it("行上已有 ledger_id 不被覆盖", async () => {
    const w = mountWizard();
    w.previewData.value = w.addRowKeys([makeRow({ ledger_id: 99 })]);
    w.selectAllValid();

    await w.confirmImport();

    const payload = mocks.confirmImportApi.mock.calls[0][0] as Array<
      Record<string, unknown>
    >;
    expect(payload[0].ledger_id).toBe(99);
  });
});

describe("模板按账户类型软联动", () => {
  function wizardWithLedgers() {
    const w = useImportWizard();
    w.ledgers.value.push(
      { id: 1, name: "华泰证券", ledger_type: "stock" } as never,
      { id: 2, name: "招商证券", ledger_type: "stock" } as never,
      { id: 3, name: "天天基金", ledger_type: "fund" } as never,
      { id: 4, name: "微众银行", ledger_type: "bank" } as never,
      { id: 5, name: "家庭", ledger_type: "family" } as never
    );
    return w;
  }

  it("选股票账户 → 默认股票标准模板；选基金/银行账户 → 默认基金标准模板", () => {
    const w = wizardWithLedgers();

    w.onAccountSelected(1);
    expect(w.selectedMode.value).toBe("standard_stock");

    w.onAccountSelected(3);
    expect(w.selectedMode.value).toBe("standard_fund");

    w.onAccountSelected(1);
    w.selectedMode.value = "standard_stock";
    w.onAccountSelected(4);
    expect(w.selectedMode.value).toBe("standard_fund");
  });

  it("手动选的模板在同族账户间保留，跨族才回落默认值", () => {
    const w = wizardWithLedgers();

    w.onAccountSelected(1);
    w.selectedMode.value = "cms_stock";
    w.onAccountSelected(2);
    expect(w.selectedMode.value).toBe("cms_stock");

    w.onAccountSelected(3);
    expect(w.selectedMode.value).toBe("standard_fund");
  });

  it("模板下拉：匹配项排前但不隐藏跨族模板（银行账户可见全部 8 个模板）", () => {
    const w = wizardWithLedgers();

    w.selectedLedgerId.value = 1;
    w.onAccountSelected(1);
    expect(w.availableModes.value.map(m => m.value).slice(0, 3)).toEqual([
      "standard_stock",
      "ths",
      "cms_stock"
    ]);
    expect(w.availableModes.value).toHaveLength(8);

    w.selectedLedgerId.value = 4;
    w.onAccountSelected(4);
    expect(w.availableModes.value[0].value).toBe("standard_fund");
    expect(w.availableModes.value).toHaveLength(8);
    expect(w.availableModes.value.map(m => m.value)).toContain(
      "standard_stock"
    );
  });

  it("账户分组含银行账户（导入目标可选银行账户）", () => {
    const w = wizardWithLedgers();
    const labels = w.ledgerGroups.value.map(g => g.label);
    expect(labels).toContain("银行账户");
    const bankGroup = w.ledgerGroups.value.find(g => g.label === "银行账户");
    expect(bankGroup?.ledgers.map(l => l.id)).toEqual([4]);
  });
});

describe("导入完成落到账本详情", () => {
  it("主落点是目标账户的 LedgerDetail，缺账户时才兜底流水页", () => {
    const w = mountWizard();

    w.goToLedgerDetail();
    expect(mocks.routerPush).toHaveBeenCalledWith({
      name: "LedgerDetail",
      params: { id: String(ACCOUNT.id) }
    });

    mocks.routerPush.mockClear();
    w.selectedLedgerId.value = null;
    w.goToLedgerDetail();
    expect(mocks.routerPush).toHaveBeenCalledWith("/transactions");

    mocks.routerPush.mockClear();
    w.goToTransactions();
    expect(mocks.routerPush).toHaveBeenCalledWith("/transactions");
  });
});
