/**
 * #3963：首屏先渲染快照、后台静默刷新；**刷新未完成时写操作必须被闸门挡住**。
 *
 * 这条闸门存在的唯一理由是对账中心的写不可逆：批量确认会落账、清仓会改持仓、
 * 删流水没有回收站。快照可能是几小时前的，用它做这些动作等于让用户「按着旧地图
 * 拆房子」。所以用例断言的是**发不发请求**，不是「有没有某个变量」——
 * 断言状态值会让「闸门写成了但位置不对」照样通过。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  listDiscrepancies: vi.fn(),
  ignoreDiscrepancy: vi.fn(),
  undoIgnoreDiscrepancy: vi.fn(),
  runReconciliation: vi.fn(),
  getReconciliationFreshness: vi.fn(),
  applyAdjustment: vi.fn(),
  listGhostDuplicates: vi.fn(),
  listGhostDuplicateIgnores: vi.fn(),
  ignoreGhostDuplicate: vi.fn(),
  undoGhostDuplicateIgnoreById: vi.fn(),
  listDividendTaxPending: vi.fn(),
  listDanglingRefs: vi.fn(),
  listMislinkedRefs: vi.fn(),
  listUnownedRefs: vi.fn(),
  listOrphanLedgers: vi.fn(),
  getShareIntegrity: vi.fn(),
  getDividendBuyEvidence: vi.fn(),
  previewDividendRecompute: vi.fn(),
  recomputeDividendEvidence: vi.fn(),
  undoDividendRecompute: vi.fn(),
  listSettleClearedHistory: vi.fn(),
  undoSettleCleared: vi.fn()
}));

const snapshot = vi.hoisted(() => ({
  load: vi.fn(),
  save: vi.fn(),
  clear: vi.fn()
}));

const seen = vi.hoisted(() => ({ warnings: [] as string[] }));

vi.mock("@/api/reconciliation", () => api);
vi.mock("@/api/transaction", () => ({ deleteTransaction: vi.fn() }));
vi.mock("@/api/eaccount", () => ({
  getEaccountReconciliation: vi.fn().mockResolvedValue({ data: { items: [] } })
}));
vi.mock("@/components/EaccountReconcilePanel/useActions", () => ({
  useEaccountActions: () => ({
    actingRecordId: { value: null },
    actingAction: { value: null },
    runAttribution: vi.fn()
  })
}));
vi.mock("@/composables/useReconDraft", () => ({
  useReconDraft: () => ({ getDraft: () => Promise.resolve({ rows: [] }) })
}));
vi.mock("element-plus", () => {
  const toast = () => undefined;
  return {
    ElMessage: Object.assign(toast, {
      success: () => undefined,
      error: () => undefined,
      info: () => undefined,
      warning: (msg: string) => {
        seen.warnings.push(msg);
      }
    }),
    ElMessageBox: { confirm: vi.fn().mockResolvedValue("confirm") },
    ElButton: { name: "ElButton" }
  };
});

/** 快照层单独测（useWorkbenchSnapshot.spec.ts），这里只桩它「有没有数据」 */
vi.mock("../useWorkbenchSnapshot", () => ({
  useWorkbenchSnapshot: () => snapshot,
  resetSnapshotIdentity: () => undefined,
  // 真实导出照搬：阈值与时间格式化是判据的一部分，桩成假值会让「旧不旧」测不出来
  SNAPSHOT_STALE_MS: 30 * 60 * 1000,
  formatSnapshotTime: (at: number | null | undefined) => (at ? "X 时间" : ""),
  purgeWorkbenchSnapshots: () => Promise.resolve()
}));

import { useWorkbenchDomains } from "../useWorkbenchDomains";
import type { DiscrepancyItem } from "@/api/reconciliation";

function row(id: number): DiscrepancyItem {
  return {
    id,
    domain: "B",
    symbol: "S1",
    discrepancy_type: "quantity",
    diff: -40
  } as DiscrepancyItem;
}

function snapshotPayload(savedAt: number = Date.now()) {
  return {
    version: 1,
    savedAt,
    data: {
      discs: [row(99)],
      eItems: [],
      ghostGroups: [],
      ghostIgnored: [],
      taxItems: [],
      taxTotals: {
        totalCents: 0,
        pendingCount: 0,
        deferredCount: 0,
        exemptCount: 0
      },
      danglingRefs: null,
      orphanLedgers: null,
      shareItems: [],
      dividendEvidenceItems: [],
      pendingDraftCount: 3
    }
  };
}

describe("#3963 首屏快照期间的写闸门", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    seen.warnings.length = 0;
    snapshot.load.mockResolvedValue(null);
    snapshot.save.mockResolvedValue(true);

    api.listDiscrepancies.mockResolvedValue({ data: [] });
    api.ignoreDiscrepancy.mockResolvedValue({ data: { id: 7 } });
    api.getReconciliationFreshness.mockResolvedValue({
      data: { stale: false }
    });
    api.listGhostDuplicates.mockResolvedValue({ data: { groups: [] } });
    api.listGhostDuplicateIgnores.mockResolvedValue({ data: [] });
    api.listDividendTaxPending.mockResolvedValue({ data: { items: [] } });
    api.listDanglingRefs.mockResolvedValue({ data: null });
    api.listMislinkedRefs.mockResolvedValue({ data: null });
    api.listUnownedRefs.mockResolvedValue({ data: null });
    api.listOrphanLedgers.mockResolvedValue({ data: null });
    api.getShareIntegrity.mockResolvedValue({ data: { items: [] } });
    api.getDividendBuyEvidence.mockResolvedValue({ data: { items: [] } });
    api.listSettleClearedHistory.mockResolvedValue({ data: { items: [] } });
  });

  it("有快照时：刷新期间写操作被拦，刷新结束后恢复", async () => {
    snapshot.load.mockResolvedValue(snapshotPayload());
    // 吊住差异接口，模拟「后台还在刷」
    let release: () => void = () => undefined;
    api.listDiscrepancies.mockReturnValue(
      new Promise(resolve => {
        release = () => resolve({ data: [] });
      })
    );

    const wb = useWorkbenchDomains();
    const loading = wb.loadAll();

    await vi.waitFor(() => {
      expect(wb.writesBlocked.value).toBe(true);
    });
    // 快照已经上屏：用户能看见上次的队列（不是空列表）
    expect(wb.discs.value).toHaveLength(1);

    await wb.handleIgnore(row(7));
    expect(api.ignoreDiscrepancy).not.toHaveBeenCalled();
    expect(seen.warnings).toContain("正在核对最新数据，稍候再操作");

    release();
    await loading;

    expect(wb.writesBlocked.value).toBe(false);
    await wb.handleIgnore(row(7));
    expect(api.ignoreDiscrepancy).toHaveBeenCalledWith(7, { permanent: false });
  });

  it("首次进入（无快照）不拦：整屏 loading 已经挡住一切，多一道锁只会让人点了没反应", async () => {
    snapshot.load.mockResolvedValue(null);
    // 吊住另一个域的 loader：差异接口要留给 handleIgnore 刷新用，不能一起吊
    let release: () => void = () => undefined;
    api.listOrphanLedgers.mockReturnValue(
      new Promise(resolve => {
        release = () => resolve({ data: null });
      })
    );

    const wb = useWorkbenchDomains();
    const loading = wb.loadAll();

    // loadAll 先 await 读快照（异步），所以「刷新中」要等一拍才为真
    await vi.waitFor(() => {
      expect(wb.refreshing.value).toBe(true);
    });
    expect(wb.writesBlocked.value).toBe(false);
    await wb.handleIgnore(row(7));
    expect(api.ignoreDiscrepancy).toHaveBeenCalled();

    release();
    await loading;
  });

  it("任一 loader 失败就不落快照：半截数据落盘比慢一点更糟", async () => {
    snapshot.load.mockResolvedValue(null);
    api.listDiscrepancies.mockRejectedValue(new Error("boom"));

    const wb = useWorkbenchDomains();
    await wb.loadAll();

    expect(snapshot.save).not.toHaveBeenCalled();
  });

  it("全部 loader 成功后才落快照，失败时读快照失败也不影响首屏", async () => {
    snapshot.load.mockRejectedValue(new Error("idb broken"));

    const wb = useWorkbenchDomains();
    await wb.loadAll();

    expect(snapshot.save).toHaveBeenCalledTimes(1);
    expect(wb.writesBlocked.value).toBe(false);
  });
  /* 判据是「数据年龄」，不是「是否来自快照」（#3963 复核）：
     刷新失败那一刻手里的往往正是最旧的数据，而「刷新结束就放开」的写法恰好会放行。 */
  it("刷新失败 + 快照陈旧 ⇒ 仍然拦，并说明这是哪时的数据", async () => {
    snapshot.load.mockResolvedValue(
      snapshotPayload(Date.now() - 3 * 60 * 60 * 1000)
    );
    // 让一个 loader 失败：刷新没成功，手里的仍是 3 小时前的快照
    api.listOrphanLedgers.mockRejectedValue(new Error("boom"));

    const wb = useWorkbenchDomains();
    await wb.loadAll();

    expect(wb.refreshing.value).toBe(false);
    expect(wb.writesBlocked.value).toBe(true);
    expect(wb.snapshotNotice.value).toContain("刷新没成功");

    await wb.handleIgnore(row(7));
    expect(api.ignoreDiscrepancy).not.toHaveBeenCalled();
  });

  it("刷新失败但快照只有 1 分钟 ⇒ 放开：旁边就有重试，不必锁死写入口", async () => {
    snapshot.load.mockResolvedValue(snapshotPayload(Date.now() - 60 * 1000));
    api.listOrphanLedgers.mockRejectedValue(new Error("boom"));

    const wb = useWorkbenchDomains();
    await wb.loadAll();

    expect(wb.snapshotNotice.value).toContain("刷新没成功");
    expect(wb.writesBlocked.value).toBe(false);
    await wb.handleIgnore(row(7));
    expect(api.ignoreDiscrepancy).toHaveBeenCalled();
  });

  it("页面开着不动很久：闸门按点击那一刻算陈旧度，不吃算过的旧结论", async () => {
    const savedAt = Date.now() - 60 * 1000;
    snapshot.load.mockResolvedValue(snapshotPayload(savedAt));
    // 刷新没成功 ⇒ 数据一直是快照
    api.listOrphanLedgers.mockRejectedValue(new Error("boom"));

    const wb = useWorkbenchDomains();
    await wb.loadAll();
    // 刚打开时只隔了 1 分钟：不拦
    expect(wb.writesBlocked.value).toBe(false);

    const realNow = Date.now;
    Date.now = () => savedAt + 40 * 60 * 1000; // 同一页面挂了 40 分钟
    try {
      await wb.handleIgnore(row(7));
    } finally {
      Date.now = realNow;
    }

    expect(api.ignoreDiscrepancy).not.toHaveBeenCalled();
    expect(seen.warnings).toContain("正在核对最新数据，稍候再操作");
  });

  it("刷新成功过 ⇒ 快照再旧也不拦（数据就是服务端的）", async () => {
    snapshot.load.mockResolvedValue(
      snapshotPayload(Date.now() - 8 * 60 * 60 * 1000)
    );

    const wb = useWorkbenchDomains();
    await wb.loadAll();

    expect(wb.writesBlocked.value).toBe(false);
    expect(wb.snapshotNotice.value).toBe("");
  });
});
