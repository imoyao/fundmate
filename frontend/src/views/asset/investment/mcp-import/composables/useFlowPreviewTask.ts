// 异步流水预览的「建任务 → 轮询 → 收口」状态机。
//
// 为什么单独成文件：轮询是个状态机（起、停、超时、取消、进度），塞进 useFlowImport
// 会和「勾选/分页/提交」混在一起；而且和 mcp-reconcile/useMcpSyncTask 同款拆分，
// 两边读起来一致。真异步的关键是任务落在后端，前端只是问「好了没、拉到哪了」。

import { ref } from "vue";
import {
  fetchFlowPreviewTask,
  startFlowPreviewTask,
  type McpFlowPreview,
  type McpFlowPreviewTask
} from "@/api/mcp";
import { AUTH_ERROR_RE } from "@/views/mcp-connections/mcpServices";

/** 轮询间隔：详情拉取 ~70s，1.2s 一次足够灵敏又不打满后端 */
const POLL_INTERVAL_MS = 1200;
/** 兜底上限：后端 5 分钟会把孤儿任务收成超时，这里只负责别让页面空等 */
const POLL_MAX_MS = 180_000;

export type PreviewTaskFailureKind = "failed" | "timeout" | "cancelled";

/** 失败时做成 axios 形状，复用 errorMessage()/isMcpAuthError() 的既有判断。 */
export class PreviewTaskError extends Error {
  readonly kind: PreviewTaskFailureKind;
  readonly response?: { status: number; data: { message: string } };

  constructor(message: string, kind: PreviewTaskFailureKind, status: number) {
    super(message);
    this.name = "PreviewTaskError";
    this.kind = kind;
    this.response = { status, data: { message } };
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise(resolve => setTimeout(resolve, ms));
}

export function useFlowPreviewTask() {
  const taskId = ref<number | null>(null);
  /** 当前进度（0/total 表示还在建任务或全命中缓存），供按钮旁的进度条显示 */
  const done = ref(0);
  const total = ref(0);
  let cancelled = false;

  /** 停止轮询（离开页面时调用）。任务在后端继续，结果不会丢。 */
  function stop(): void {
    cancelled = true;
  }

  function applyProgress(task: McpFlowPreviewTask): void {
    done.value = task.progress?.done ?? 0;
    total.value = task.progress?.total ?? 0;
  }

  async function waitForResult(
    provider: string,
    task: McpFlowPreviewTask
  ): Promise<McpFlowPreviewTask> {
    const deadline = Date.now() + POLL_MAX_MS;
    let current = task;
    applyProgress(current);
    try {
      while (current.status === "running") {
        if (cancelled) throw new PreviewTaskError("", "cancelled", 202);
        if (Date.now() > deadline) {
          throw new PreviewTaskError(
            `流水仍在进行（任务 #${current.task_id}），可稍后回到本页查看`,
            "timeout",
            202
          );
        }
        await sleep(POLL_INTERVAL_MS);
        // stop() 可能在 sleep 期间发生：这里先拦一次，避免卸载后还白打一发后端。
        if (cancelled) throw new PreviewTaskError("", "cancelled", 202);
        current = (await fetchFlowPreviewTask(provider, current.task_id)).data;
        applyProgress(current);
      }
    } finally {
      // 保留最后一次进度，不在这里清零——终态的 done/total 对结果页有意义。
    }
    return current;
  }

  function settle(task: McpFlowPreviewTask): McpFlowPreview {
    if (task.status === "success" && task.result) return task.result;
    const reason = task.error || "流水拉取失败，请稍后重试";
    throw new PreviewTaskError(
      reason,
      "failed",
      AUTH_ERROR_RE.test(reason) ? 400 : 502
    );
  }

  /** 发起预览并等到终态：成功返回预览结果，失败抛 PreviewTaskError。 */
  async function run(payload: {
    provider: string;
    account: { group: string; id: string };
    account_name?: string;
    ledger_id: number;
    mode: "history" | "opening";
    as_of?: string;
    start?: string;
    end?: string;
  }): Promise<McpFlowPreview> {
    cancelled = false;
    done.value = 0;
    total.value = 0;
    const created = await startFlowPreviewTask(payload.provider, payload);
    taskId.value = created.data.task_id;
    if (created.data.status !== "running") return settle(created.data);
    return settle(await waitForResult(payload.provider, created.data));
  }

  return { run, stop, taskId, done, total };
}
