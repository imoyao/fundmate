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
const POLL_MAX_ATTEMPTS = 25;

export interface ManagerNarrativeOutcome {
  narrative: ManagerNarrativePayload | null;
  label: string;
  stage: ManagerReportTaskStatus;
}

function sleep(ms: number): Promise<void> {
  return new Promise(resolve => setTimeout(resolve, ms));
}

export async function waitForManagerNarrative(
  data: { mgr_code: string; legs?: string },
  onStage?: (stage: ManagerReportTaskStatus) => void
): Promise<ManagerNarrativeOutcome> {
  const created = await createManagerReportTask({
    ...data,
    audience: "public"
  });
  let task: ManagerReportTaskResult = created.data;
  onStage?.(task.status);

  if (ACTIVE_STAGES.has(task.status)) {
    for (
      let i = 0;
      i < POLL_MAX_ATTEMPTS && ACTIVE_STAGES.has(task.status);
      i += 1
    ) {
      await sleep(POLL_INTERVAL_MS);
      const polled = await getManagerReportTask({ task_id: task.task_id });
      task = polled.data;
      onStage?.(task.status);
    }
  }

  const result = task.status === "ready" ? task.result : null;
  return {
    narrative: result?.status === "ok" ? result.narrative : null,
    label: result?.label || "AI 解释 · 待核对",
    stage: task.status
  };
}
