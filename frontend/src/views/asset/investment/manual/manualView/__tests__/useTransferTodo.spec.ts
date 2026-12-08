import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * 套利待办 composable（设计 docs/working-notes/lof-arbitrage-entry-flow-2026-12-06.md §3）。
 *
 * 这里只钉「前端自己算的那部分」：本地忽略的指纹、预填 id 的传递方向、提交后
 * 只对「刚买的那只」提示。**判据不在这里测**——它在后端
 * `backend/tests/services/test_lof_transfer_todo.py`（那边才有真库口径）。
 */

const getTransferTodos = vi.fn();
const info = vi.fn();

vi.mock("@/api/positions", () => ({
  getTransferTodos: (...args: unknown[]) => getTransferTodos(...args)
}));
vi.mock("element-plus", () => ({
  ElMessage: { info: (...args: unknown[]) => info(...args) }
}));

const { useTransferTodo } = await import("../useTransferTodo");

function item(overrides: Record<string, unknown> = {}) {
  return {
    position_id: 1048,
    symbol: "161715",
    name: "大宗商品LOF",
    exchange_symbol: "SZ161715",
    quantity: 390,
    ledger_id: 12,
    ledger_name: "同花顺（银河证券）",
    last_buy_date: "2026-01-28",
    estimated_ready_date: null,
    transferable_now: true,
    reason: "exchange_trace" as const,
    ...overrides
  };
}

function makeDeps() {
  return { setLedgerId: vi.fn(), setStockOp: vi.fn() };
}

/** 最小 localStorage：本仓 vitest 是 node 环境，没有它可用 */
function memoryStorage() {
  const store = new Map<string, string>();
  return {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, String(v)),
    removeItem: (k: string) => void store.delete(k),
    clear: () => store.clear()
  };
}

describe("useTransferTodo", () => {
  beforeEach(() => {
    // 本仓 vitest 跑 node 环境（无 DOM），localStorage 要自己钉（忽略名单的唯一载体）
    vi.stubGlobal("localStorage", memoryStorage());
    getTransferTodos.mockReset();
    info.mockReset();
  });

  it("拉不到待办时降级为空，而不是抛给记账页", async () => {
    getTransferTodos.mockRejectedValue(new Error("boom"));
    const todo = useTransferTodo(makeDeps());

    await todo.reload();

    expect(todo.todos.value).toBeNull();
    expect(todo.pendingTransfer.value).toEqual([]);
  });

  it("点「转场内」= 切账户 + 切转托管 + 交出持仓 id（不重算份额）", async () => {
    const deps = makeDeps();
    const todo = useTransferTodo(deps);

    todo.startTransfer(item());

    expect(deps.setLedgerId).toHaveBeenCalledWith(12);
    expect(deps.setStockOp).toHaveBeenCalledWith("transfer");
    expect(todo.transferPrefillPositionId.value).toBe(1048);
  });

  it("「本次忽略」按「持仓 + 份数」做指纹：份额变了会重新出现", async () => {
    const todo = useTransferTodo(makeDeps());
    getTransferTodos.mockResolvedValue({
      data: { pending_transfer: [item()] }
    });
    await todo.reload();

    todo.dismiss(item());
    expect(todo.pendingTransfer.value).toHaveLength(0);

    // 部分转托管后剩 290 份 ⇒ 是另一条待办，不能被上一次忽略永久藏起来
    getTransferTodos.mockResolvedValue({
      data: { pending_transfer: [item({ quantity: 290 })] }
    });
    await todo.reload();
    expect(todo.pendingTransfer.value).toHaveLength(1);
  });

  it("提交后只对「刚出现的 new_buy」提示，老仓不喊", async () => {
    const todo = useTransferTodo(makeDeps());
    getTransferTodos.mockResolvedValue({
      data: { pending_transfer: [item()] }
    });
    await todo.reload();

    getTransferTodos.mockResolvedValue({
      data: {
        pending_transfer: [
          item(),
          item({
            position_id: 2001,
            symbol: "160222",
            quantity: 100,
            reason: "new_buy",
            estimated_ready_date: "2026-12-09"
          })
        ]
      }
    });
    await todo.reloadAfterSubmit();

    expect(info).toHaveBeenCalledTimes(1);
    expect(String(info.mock.calls[0][0])).toContain("160222");
    expect(String(info.mock.calls[0][0])).toContain("2026-12-09");
  });

  it("提交后若只多出老仓（无 new_buy），不弹提示", async () => {
    const todo = useTransferTodo(makeDeps());
    getTransferTodos.mockResolvedValue({ data: { pending_transfer: [] } });
    await todo.reload();

    getTransferTodos.mockResolvedValue({
      data: { pending_transfer: [item()] }
    });
    await todo.reloadAfterSubmit();

    expect(info).not.toHaveBeenCalled();
  });
});
