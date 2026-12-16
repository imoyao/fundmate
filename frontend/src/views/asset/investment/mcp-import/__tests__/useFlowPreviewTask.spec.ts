// 异步预览轮询状态机的回归网。
//
// 判据不是「能拿到结果」，而是：终态一定收敛（不无限轮询）、进度逐次更新、
// 停止后不再打后端、失败包装成 axios 同形错误（isMcpAuthError 不用分叉）。
// 与 mcp-reconcile/useMcpSyncTask.spec.ts 同款结构。

import { beforeEach, describe, expect, it, vi } from "vitest";

const { startFlowPreviewTask, fetchFlowPreviewTask } = vi.hoisted(() => ({
  startFlowPreviewTask: vi.fn(),
  fetchFlowPreviewTask: vi.fn()
}));

vi.mock("@/api/mcp", () => ({ startFlowPreviewTask, fetchFlowPreviewTask }));

import { isMcpAuthError } from "@/views/mcp-connections/mcpServices";
import {
  PreviewTaskError,
  useFlowPreviewTask
} from "../composables/useFlowPreviewTask";

const PAYLOAD = {
  provider: "ttfund",
  account: { group: "fund_key", id: "80381665" },
  account_name: "天天基金",
  ledger_id: 12,
  mode: "history" as const
};

const RESULT = {
  mode: "history" as const,
  provider: "ttfund",
  account: { group: "fund_key", id: "80381665" },
  ledger: { id: 12, name: "测试账本" },
  ledger_empty: false,
  as_of: "2026-12-16",
  counts: { total: 2, new: 2, duplicate: 0, error: 0 },
  rows: []
};

function task(status: "running" | "success" | "error", patch: object = {}) {
  return {
    task_id: 7,
    status,
    reused: false,
    provider: "ttfund",
    account: { group: "fund_key", id: "80381665" },
    ledger_id: 12,
    mode: "history",
    progress: { done: 0, total: 0 },
    result: null,
    error: null,
    created_at: null,
    started_at: null,
    finished_at: null,
    ...patch
  };
}

beforeEach(() => {
  startFlowPreviewTask.mockReset();
  fetchFlowPreviewTask.mockReset();
  vi.useFakeTimers();
});

describe("useFlowPreviewTask", () => {
  it("轮询到 success 才交出结果，进度逐次更新", async () => {
    startFlowPreviewTask.mockResolvedValue({ data: task("running") });
    fetchFlowPreviewTask
      .mockResolvedValueOnce({
        data: task("running", { progress: { done: 3, total: 10 } })
      })
      .mockResolvedValueOnce({
        data: task("success", {
          progress: { done: 10, total: 10 },
          result: RESULT
        })
      });

    const flow = useFlowPreviewTask();
    const promise = flow.run(PAYLOAD);
    await vi.advanceTimersByTimeAsync(1200 * 2);
    const result = await promise;

    expect(result).toEqual(RESULT);
    expect(flow.taskId.value).toBe(7);
    expect(flow.total.value).toBe(10);
    expect(flow.done.value).toBe(10);
    expect(fetchFlowPreviewTask).toHaveBeenCalledTimes(2);
  });

  it("建任务即 success 时不轮询，直接收口", async () => {
    startFlowPreviewTask.mockResolvedValue({
      data: task("success", { progress: { done: 5, total: 5 }, result: RESULT })
    });

    const flow = useFlowPreviewTask();
    const result = await flow.run(PAYLOAD);

    expect(result).toEqual(RESULT);
    expect(fetchFlowPreviewTask).not.toHaveBeenCalled();
  });

  it("任务 error 抛成 axios 同形错误，授权类错误可被识别", async () => {
    startFlowPreviewTask.mockResolvedValue({ data: task("running") });
    fetchFlowPreviewTask.mockResolvedValue({
      data: task("error", { error: "连接授权已失效，请重新授权" })
    });

    const flow = useFlowPreviewTask();
    // 立刻挂 catch，避免 advanceTimers 期间 reject 被判成 unhandled。
    const settled = flow.run(PAYLOAD).then(
      () => null,
      e => e
    );
    await vi.advanceTimersByTimeAsync(1200);
    const err = await settled;
    expect(err).toBeInstanceOf(PreviewTaskError);
    expect(isMcpAuthError(err)).toBe(true);
  });

  it("stop 后不再轮询，抛 cancelled", async () => {
    startFlowPreviewTask.mockResolvedValue({ data: task("running") });
    fetchFlowPreviewTask.mockResolvedValue({ data: task("running") });

    const flow = useFlowPreviewTask();
    const settled = flow.run(PAYLOAD).then(
      () => null,
      e => e
    );
    await vi.advanceTimersByTimeAsync(1200);
    flow.stop();
    await vi.advanceTimersByTimeAsync(1200);

    const err = await settled;
    expect(err).toMatchObject({ kind: "cancelled" });
    // stop 前只轮询了一次（第二次 sleep 后被取消拦下，不再打后端）
    expect(fetchFlowPreviewTask).toHaveBeenCalledTimes(1);
  });
});
