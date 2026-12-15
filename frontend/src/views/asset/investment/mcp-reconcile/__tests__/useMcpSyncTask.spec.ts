// 对账轮询状态机的回归网。
//
// 为什么值得单独测：这套逻辑现在是「对账失败」这类告警的唯一出口——
// 建任务失败、任务失败、授权过期、用户关窗、真超时，五种情况必须走出**不同**的
// 界面（弹错 / 翻「重新授权」/ 什么都不做），而它们原来都被同一句兜底文案吃掉。
//
// 关键判据不是「能拿到结果」，而是：终态一定收敛（不许无限轮询）、停止后不再打后端、
// 失败被包装成 axios 同形错误（这样 isMcpAuthError / errorMessageOf 不用分叉）。

import { beforeEach, describe, expect, it, vi } from "vitest";

const { startMcpSync, fetchMcpSyncTask } = vi.hoisted(() => ({
  startMcpSync: vi.fn(),
  fetchMcpSyncTask: vi.fn()
}));

vi.mock("@/api/mcp", () => ({ startMcpSync, fetchMcpSyncTask }));

import { isMcpAuthError } from "@/views/mcp-connections/mcpServices";
import { SyncTaskError, useMcpSyncTask } from "../useMcpSyncTask";

const PAYLOAD = {
  accounts: [{ group: "fund_key", id: "80381665" }],
  ledger_id: 12
};

function task(status: "running" | "success" | "error", patch: object = {}) {
  return {
    task_id: 7,
    status,
    reused: false,
    provider: "tzzb",
    account: { group: "fund_key", id: "80381665" },
    ledger_id: 12,
    result: null,
    error: null,
    created_at: null,
    started_at: null,
    finished_at: null,
    ...patch
  };
}

const RESULT = {
  mode: "reconcile",
  wrote: false,
  tool: "queryStockPosition",
  provider: "tzzb",
  account: { group: "fund_key", id: "80381665" },
  ledger: { id: 12, name: "测试账本" },
  as_of: "2026-11-29T13:30:00+08:00",
  confidence: "high",
  ledger_state: "ok",
  reasons: [],
  account_summary: {
    upstream: {
      availableFunds: 100,
      totalMarketValue: 900,
      totalAsset: 1000,
      totalLiability: 0
    },
    local: { positionCount: 1, marketValue: 900, dormantCount: 0 },
    diff: { marketValue: 0 }
  },
  counts: {
    upstream: 1,
    match: 1,
    only_upstream: 0,
    only_local: 0,
    quantity_diff: 0,
    market_value_diff: 0,
    cost_diff: 0,
    dormant_local: 0
  },
  rows: []
};

beforeEach(() => {
  startMcpSync.mockReset();
  fetchMcpSyncTask.mockReset();
  vi.useFakeTimers();
});

describe("useMcpSyncTask", () => {
  it("轮询到 success 才交出结果，建任务只发一次", async () => {
    startMcpSync.mockResolvedValue({ data: task("running") });
    fetchMcpSyncTask
      .mockResolvedValueOnce({ data: task("running") })
      .mockResolvedValueOnce({ data: task("success", { result: RESULT }) });

    const { run } = useMcpSyncTask(() => "tzzb");
    const pending = run(PAYLOAD);
    await vi.runAllTimersAsync();

    await expect(pending).resolves.toEqual(RESULT);
    expect(startMcpSync).toHaveBeenCalledTimes(1);
    expect(fetchMcpSyncTask).toHaveBeenCalledTimes(2); // 第一次还在跑，第二次成功
  });

  it("provider 在开跑时取，不在 setup 时取（常驻组件传 props 抄下来的那次 405）", async () => {
    // 真机复现：SyncDialog 常驻挂载 ⇒ setup 时 props.provider 是 ""，
    // 用户点「开始对账」后请求打到 /api/mcp/connections//sync/，后端回
    // 「The method is not allowed for the requested URL」。判据看的是
    // 传进 API 的 provider，不是「有没有报错」。
    let provider = "";
    startMcpSync.mockResolvedValue({
      data: task("success", { result: RESULT })
    });

    const { run } = useMcpSyncTask(() => provider);
    provider = "tzzb"; // 用户点了某张连接卡之后
    await run(PAYLOAD);

    expect(startMcpSync).toHaveBeenCalledWith("tzzb", PAYLOAD);
  });

  it("provider 为空时就地失败，不发请求（不让空串拼出 405 的 URL）", async () => {
    const { run } = useMcpSyncTask(() => "");

    const error = (await run(PAYLOAD).catch(
      (e: unknown) => e
    )) as SyncTaskError;

    expect(error).toBeInstanceOf(SyncTaskError);
    expect(error.kind).toBe("failed");
    expect(isMcpAuthError(error)).toBe(false); // 不是授权问题，不能翻「重新授权」
    expect(startMcpSync).not.toHaveBeenCalled();
    expect(fetchMcpSyncTask).not.toHaveBeenCalled();
  });

  it("任务失败被包装成 axios 同形错误（授权类能翻『重新授权』）", async () => {
    startMcpSync.mockResolvedValue({ data: task("running") });
    fetchMcpSyncTask.mockResolvedValue({
      data: task("error", { error: "授权已过期，请重新连接" })
    });

    const { run } = useMcpSyncTask(() => "tzzb");
    const settled = run(PAYLOAD).catch((error: unknown) => error);
    await vi.runAllTimersAsync();

    const error = await settled;
    expect(error).toBeInstanceOf(SyncTaskError);
    expect((error as SyncTaskError).kind).toBe("failed");
    expect((error as SyncTaskError).message).toBe("授权已过期，请重新连接");
    // 关键：4xx 形状 + 后端稳定文案 ⇒ 上层 isMcpAuthError 认得出来
    expect(isMcpAuthError(error)).toBe(true);
  });

  it("非授权类失败不会被误判成过期", async () => {
    startMcpSync.mockResolvedValue({ data: task("running") });
    fetchMcpSyncTask.mockResolvedValue({
      data: task("error", { error: "同步过程中出现内部错误，请稍后重试" })
    });

    const { run } = useMcpSyncTask(() => "tzzb");
    const settled = run(PAYLOAD).catch((error: unknown) => error);
    await vi.runAllTimersAsync();

    expect(isMcpAuthError(await settled)).toBe(false);
  });

  it("stop() 后立刻停止轮询，且不当作失败", async () => {
    startMcpSync.mockResolvedValue({ data: task("running") });
    fetchMcpSyncTask.mockResolvedValue({ data: task("running") });

    const { run, stop } = useMcpSyncTask(() => "tzzb");
    const settled = run(PAYLOAD).catch((error: unknown) => error);
    await vi.advanceTimersByTimeAsync(1200); // 先让它真跑完一轮
    stop();
    await vi.runAllTimersAsync();

    const error = await settled;
    expect((error as SyncTaskError).kind).toBe("cancelled");
    const calls = fetchMcpSyncTask.mock.calls.length;
    await vi.advanceTimersByTimeAsync(10_000);
    expect(fetchMcpSyncTask.mock.calls.length).toBe(calls); // 停止后不再打后端
  });

  it("一直 running 也有上限：超时收敛，不无限轮询", async () => {
    startMcpSync.mockResolvedValue({ data: task("running") });
    fetchMcpSyncTask.mockResolvedValue({ data: task("running") });

    const { run, polling } = useMcpSyncTask(() => "tzzb");
    const settled = run(PAYLOAD).catch((error: unknown) => error);
    await vi.runAllTimersAsync();

    const error = (await settled) as SyncTaskError;
    expect(error.kind).toBe("timeout");
    expect(polling.value).toBe(false);
    expect(fetchMcpSyncTask.mock.calls.length).toBeLessThan(200);
  });
});
