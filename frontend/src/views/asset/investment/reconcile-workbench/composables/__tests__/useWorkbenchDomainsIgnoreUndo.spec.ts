/**
 * #3872：对账工作台「忽略差异」的成功提示必须带「撤销」，且撤销真的打到后端。
 *
 * 背景：同一工作台里「忽略重复组」早有撤销入口（提示「可在下方撤销」），普通差异
 * 却只有一句「已忽略」——误点一下就无法就地挽回，两个同类操作的恢复能力不一致。
 *
 * 用例跑真实 composable（只桩掉 api / EaccountReconcilePanel 依赖），断言：
 * 1. 忽略成功 → 提示文案含「已忽略该差异」，且带一个可点的「撤销」按钮；
 * 2. 点这个按钮 → 调 `undoIgnoreDiscrepancy(该行 id)`，并重拉列表；
 * 3. 撤销提示以服务端 `restored` 为准（已不在忽略状态时不谎称「已撤销」）。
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
  undoDividendRecompute: vi.fn()
}));

/** 提示记录：不依赖 element-plus 的实现细节，只记下「弹了什么」 */
const seen = vi.hoisted(() => ({
  toasts: [] as Array<{ message: unknown; duration?: number }>,
  success: [] as string[],
  errors: [] as string[]
}));

vi.mock("@/api/reconciliation", () => api);
vi.mock("@/api/transaction", () => ({ deleteTransaction: vi.fn() }));
vi.mock("@/api/eaccount", () => ({
  getEaccountReconciliation: vi.fn().mockResolvedValue({ data: { items: [] } })
}));
vi.mock("@/components/EaccountReconcilePanel/useActions", () => ({
  useEaccountActions: () => ({ acting: { value: null } })
}));
vi.mock("@/composables/useReconDraft", () => ({
  useReconDraft: () => ({ getDraft: () => ({ items: [] }) })
}));
vi.mock("element-plus", () => {
  const toast = (option: { message: unknown; duration?: number }) => {
    seen.toasts.push(option);
  };
  return {
    ElMessage: Object.assign(toast, {
      success: (msg: string) => {
        seen.success.push(msg);
      },
      error: (msg: string) => {
        seen.errors.push(msg);
      },
      warning: () => undefined
    }),
    ElMessageBox: { confirm: vi.fn() },
    ElButton: { name: "ElButton" }
  };
});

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

/** 从 toast 的 VNode 里取出「撤销」按钮的 onClick */
function undoClickOf(vnode: unknown): (() => void) | undefined {
  const span = vnode as {
    children?: Array<{ props?: { onClick?: () => void } }>;
  };
  const btn = span.children?.[1];
  return btn?.props?.onClick;
}

describe("#3872 忽略差异的撤销入口", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    seen.toasts.length = 0;
    seen.success.length = 0;
    seen.errors.length = 0;
    api.listDiscrepancies.mockResolvedValue({ data: [], total: 0 });
    api.ignoreDiscrepancy.mockResolvedValue({
      data: { id: 7, status: "ignored", is_permanent: false }
    });
    api.undoIgnoreDiscrepancy.mockResolvedValue({
      data: { id: 7, status: "pending", restored: true }
    });
  });

  it("忽略的提示不只是一句「已忽略」，而是带「撤销」动作", async () => {
    const wb = useWorkbenchDomains();
    await wb.handleIgnore(row(7));

    // 忽略本身是「临时忽略」，永久忽略不在这条路径上
    expect(api.ignoreDiscrepancy).toHaveBeenCalledWith(7, { permanent: false });

    expect(seen.toasts).toHaveLength(1);
    const toast = seen.toasts[0];
    const text = String(
      (toast.message as { children?: unknown[] }).children?.[0]
    );
    expect(text).toContain("已忽略该差异");
    // 撤销按钮存在且可点（撤销窗口 5s，与 #3870 的轻量撤销一致）
    expect(undoClickOf(toast.message)).toBeTypeOf("function");
    expect(toast.duration).toBeGreaterThanOrEqual(5000);
  });

  it("点「撤销」→ 打后端 DELETE 接口，并重拉差异列表", async () => {
    const wb = useWorkbenchDomains();
    await wb.handleIgnore(row(7));
    api.listDiscrepancies.mockClear();

    undoClickOf(seen.toasts[0].message)?.();
    await vi.waitFor(() => {
      expect(api.undoIgnoreDiscrepancy).toHaveBeenCalledWith(7);
      expect(api.listDiscrepancies).toHaveBeenCalled();
    });
  });

  it("服务端说没恢复到（restored=false）时不谎称「已撤销」", async () => {
    api.undoIgnoreDiscrepancy.mockResolvedValue({
      data: { id: 7, status: "pending", restored: false }
    });
    const wb = useWorkbenchDomains();
    await wb.handleIgnore(row(7));

    undoClickOf(seen.toasts[0].message)?.();
    await vi.waitFor(() => {
      expect(seen.success).toHaveLength(1);
    });
    expect(seen.success[0]).toContain("已不在忽略状态");
    expect(seen.success[0]).not.toContain("已撤销忽略");
  });

  // #3932：第二种语义「以后都不提醒我」必须真的写 permanent:true，且提示与临时忽略不同
  it("「以后都不提醒」写 permanent:true，提示也换成「以后不再提醒」", async () => {
    api.ignoreDiscrepancy.mockResolvedValue({
      data: { id: 7, status: "ignored", is_permanent: true }
    });
    const wb = useWorkbenchDomains();
    await wb.handleIgnore(row(7), true);

    expect(api.ignoreDiscrepancy).toHaveBeenCalledWith(7, { permanent: true });

    const text = String(
      (seen.toasts[0].message as { children?: unknown[] }).children?.[0]
    );
    expect(text).toContain("以后不再提醒");
    expect(text).not.toContain("已忽略该差异");
    // 永久也能撤销（后端撤销会把 is_permanent 一起解锁），撤销入口不能少
    expect(undoClickOf(seen.toasts[0].message)).toBeTypeOf("function");
  });
});
