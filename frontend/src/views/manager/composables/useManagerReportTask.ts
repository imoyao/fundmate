// frontend/src/views/manager/composables/useManagerReportTask.ts
/**
 * 经理报告异步任务轮询（#4150）。
 *
 * 缓存命中（含热集离线预生成）时 `createManagerReportTask` 直接返回 ready，零轮询；
 * 冷启动才进入 worker 状态机并跨请求轮询，报告页在此期间照常渲染确定性事实层。
 */
import {
  createManagerReportTask,
  getManagerReportTask,
  type ManagerNarrativePayload,
  type ManagerReportTaskResult,
  type ManagerReportTaskStatus
} from "@/api/products";

const ACTIVE_STAGES = new Set<ManagerReportTaskStatus>([
  "facts_ready",
  "enriching",
  "drafting",
  "qcing"
]);

export const MANAGER_REPORT_STAGE_LABEL: Record<
  ManagerReportTaskStatus,
  string
> = {
  facts_ready: "事实已就绪，准备生成解释",
  enriching: "正在整理事实依据",
  drafting: "正在生成 AI 解释",
  qcing: "正在核对解释质量",
  ready: "报告已就绪",
  failed: "AI 解释暂不可用"
};

const POLL_INTERVAL_MS = 1200;
/** 前 25 次密集轮询（约 30s），之后放慢到 5s——叙事冷启动 LLM 实测可达数分钟，
 *  30s 就放弃会让「事实层可见但 AI 解释永不出现」。上限对齐后端
 *  `manager_report_task.RUNNING_TTL_SECONDS`（900s：超时任务会被后端收成 failed）。 */
const POLL_FAST_ATTEMPTS = 25;
const POLL_SLOW_INTERVAL_MS = 5000;
/** 与后端 `manager_report_task.RUNNING_TTL_SECONDS` 同值（900s），改一处要同步另一处 */
const REPORT_TASK_TTL_SECONDS = 900;
const POLL_MAX_ATTEMPTS =
  POLL_FAST_ATTEMPTS +
  Math.ceil(
    (REPORT_TASK_TTL_SECONDS - (POLL_FAST_ATTEMPTS * POLL_INTERVAL_MS) / 1000) /
      (POLL_SLOW_INTERVAL_MS / 1000)
  );

export interface ManagerNarrativeOutcome {
  narrative: ManagerNarrativePayload | null;
  label: string;
  stage: ManagerReportTaskStatus;
  /** 任务失败时后端落库的失败原因（配额耗尽等业务文案）；非失败态或轮询耗尽为 null。 */
  error: string | null;
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise(resolve => {
    if (signal?.aborted) {
      resolve();
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    function onAbort() {
      clearTimeout(timer);
      resolve();
    }
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

export async function waitForManagerNarrative(
  data: { mgr_code: string; legs?: string },
  onStage?: (stage: ManagerReportTaskStatus) => void,
  signal?: AbortSignal
): Promise<ManagerNarrativeOutcome> {
  const created = await createManagerReportTask({
    ...data,
    audience: "public"
  });
  let task: ManagerReportTaskResult = created.data;
  if (signal?.aborted) return finish(task);

  onStage?.(task.status);

  if (ACTIVE_STAGES.has(task.status)) {
    for (
      let i = 0;
      i < POLL_MAX_ATTEMPTS && ACTIVE_STAGES.has(task.status);
      i += 1
    ) {
      await sleep(
        i < POLL_FAST_ATTEMPTS ? POLL_INTERVAL_MS : POLL_SLOW_INTERVAL_MS,
        signal
      );
      // 组件卸载 / 换经理：立刻停轮询，不再发请求（否则旧实例后台空转 15 分钟）
      if (signal?.aborted) return finish(task);
      const polled = await getManagerReportTask({ task_id: task.task_id });
      if (signal?.aborted) return finish(task);
      task = polled.data;
      onStage?.(task.status);
    }
  }

  return finish(task);
}

function finish(task: ManagerReportTaskResult): ManagerNarrativeOutcome {
  const result = task.status === "ready" ? task.result : null;
  return {
    narrative: result?.status === "ok" ? result.narrative : null,
    label: result?.label || "AI 解释 · 待核对",
    // 轮询额度耗尽仍在生成：按 failed 收尾（页面停止显示「正在生成…」），
    // 后端 worker 后续完成时刷新页面仍能命中 ready / 缓存。
    stage: ACTIVE_STAGES.has(task.status) ? "failed" : task.status,
    error: task.status === "failed" ? task.error : null
  };
}
