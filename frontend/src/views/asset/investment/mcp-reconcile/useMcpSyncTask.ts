// 同步任务的「建任务 → 轮询 → 收口」薄封装（异步化）。
//
// 为什么单独成文件而不是写在 SyncDialog 里：轮询是个状态机（起、停、超时、取消），
// 塞进对话框既有变量又要清定时器，是「交互 bug 的温床」；而且 SyncDialog 已贴着
// 400 行页面规模闸门（scripts/check_vue_size.mjs）。
//
// 为什么不直接用 axios 的 timeout 拉长来「假装异步」：上游取数 10~35s，拉长超时
// 只是把「等」搬到更长的时间里，页面照样卡着转圈，用户离开对话框或刷新页面结果就丢了。
// 真异步的关键是**任务落在后端**，前端只是问「好了没」。

import { ref } from "vue";
import {
  fetchMcpSyncTask,
  startMcpSync,
  type McpSyncAccount,
  type McpReconcileResult,
  type McpSyncTask
} from "@/api/mcp";
import { AUTH_ERROR_RE } from "@/views/mcp-connections/mcpServices";

/** 轮询间隔：上游 10~35s，1.2s 一次足够灵敏又不至于打满后端 */
const POLL_INTERVAL_MS = 1200;
/** 兜底上限：超过就不再轮询（后端 5 分钟会把孤儿任务收成超时，这里只负责别让页面空等） */
const POLL_MAX_MS = 180_000;

export type SyncTaskFailureKind = "failed" | "timeout" | "cancelled";

/**
 * 同步失败：**故意做成 axios 错误的形状**（`response.status` / `response.data.message`），
 * 这样 `errorMessage()` 与 `isMcpAuthError()` 不用为异步链路再写一套判断——
 * 异步之后失败发生在 worker 里，没有真 HTTP 响应可拿，只能由前端按同一契约补出来。
 */
export class SyncTaskError extends Error {
  readonly kind: SyncTaskFailureKind;
  readonly response?: { status: number; data: { message: string } };

  constructor(message: string, kind: SyncTaskFailureKind, status: number) {
    super(message);
    this.name = "SyncTaskError";
    this.kind = kind;
    this.response = { status, data: { message } };
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise(resolve => setTimeout(resolve, ms));
}

/**
 * @param currentProvider **取当前值的函数**，不能直接传 `props.provider`。
 * 传值等于在 setup 那一刻把它抄下来：SyncDialog 在页面上是常驻挂载的（用
 * `v-model:visible` 控制显隐），挂载时 provider 还是空字符串，之后用户点哪张卡
 * 都改不到这里抄走的那一份 —— 请求就打到 `/api/mcp/connections//sync/`，
 * 后端只回 405「The method is not allowed for the requested URL」。
 */
export function useMcpSyncTask(currentProvider: () => string) {
  /** 当前任务号（失败时可用于排查；也方便未来做「同步记录」跳转） */
  const taskId = ref<number | null>(null);
  const polling = ref(false);
  let cancelled = false;

  /** 取 provider，空值就地失败：绝不用空串去拼 URL（那会变成 405，排查成本极高） */
  function requireProvider(): string {
    const provider = currentProvider();
    if (!provider) {
      throw new SyncTaskError(
        "没有指定要对账的连接，请从连接详情重新打开",
        "failed",
        400
      );
    }
    return provider;
  }

  /** 停止轮询（关闭对话框 / 离开页面时调用）。任务在后端继续，结果不会丢。 */
  function stop(): void {
    cancelled = true;
    polling.value = false;
  }

  async function waitForResult(
    provider: string,
    task: McpSyncTask
  ): Promise<McpSyncTask> {
    polling.value = true;
    const deadline = Date.now() + POLL_MAX_MS;
    let current = task;
    try {
      while (current.status === "running") {
        if (cancelled) throw new SyncTaskError("", "cancelled", 202);
        if (Date.now() > deadline) {
          throw new SyncTaskError(
            `同步仍在进行（任务 #${current.task_id}），可稍后回到本页再试`,
            "timeout",
            202
          );
        }
        await sleep(POLL_INTERVAL_MS);
        current = (await fetchMcpSyncTask(provider, current.task_id)).data;
      }
    } finally {
      polling.value = false;
    }
    return current;
  }

  /** 终态 → 结果或异常：success 交出 result，error 抛成 axios 形状的错误 */
  function settle(task: McpSyncTask): McpReconcileResult {
    if (task.status === "success" && task.result) return task.result;
    const reason = task.error || "对账失败，请稍后重试";
    // 授权类失败要让卡片翻成「重新授权」（#3303），所以状态码沿用 4xx 契约
    throw new SyncTaskError(
      reason,
      "failed",
      AUTH_ERROR_RE.test(reason) ? 400 : 502
    );
  }

  /**
   * 发起对账并等到终态。成功返回对账结果；失败抛 `SyncTaskError`。
   * 建任务本身的错误（422 账户/账本不合法、5xx）原样上抛 axios 错误，不包装。
   */
  async function run(payload: {
    accounts: McpSyncAccount[];
    ledger_id: number;
  }): Promise<McpReconcileResult> {
    cancelled = false;
    // provider 在**开跑时**取，不在 setup 时取（见入参注释）
    const provider = requireProvider();
    const created = await startMcpSync(provider, payload);
    taskId.value = created.data.task_id;
    // 后端建任务后恒返回 running（响应在起线程之前取快照），但仍按状态兜底：
    // 万一将来并发复用返回的是已完成任务，这里也能直接收口
    if (created.data.status !== "running") return settle(created.data);
    return settle(await waitForResult(provider, created.data));
  }

  return { run, stop, polling, taskId };
}
