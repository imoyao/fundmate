/**
 * 对账工作台「选中详情 + 筛选」的 URL query 编解码（#3866）。
 *
 * ## 为什么写地址栏用 `history.replaceState` 而不是 `router.replace`
 *
 * 布局层 `lay-content` 给 `<router-view>` 绑了 `:key="fullPath"`（#2706），
 * 走 router 改 query 会让**整页销毁重建**、重跑全部 loader —— 那正是本页一直
 * 「查询参数只读不写」的原因。`replaceState` 只改地址栏：刷新 / 分享能恢复状态，
 * 当前会话不重建、不重跑加载、队列滚动位置不动（同 `composables/analysisScope`
 * 的 writeUrl，2026-11-27 实测过的那条）。
 *
 * 代价：`route.query` 与实际地址栏不同步 ⇒ **读取只发生在 setup 阶段一次**
 * （`useWorkbenchActions` 里），写出去的值当前会话不读回来。别改成 watch
 * `route.query` 的双向同步，那条路在本页不成立。
 *
 * ## 口径
 * - 默认值不写进 URL（干净 URL 可分享）；
 * - 未知 query 原样保留（不吞来源 / 埋点参数）；
 * - 重复键取首值（`?segment=judge&segment=ready` 取 judge，与 domainQuery 同口径）；
 * - 非法值回落默认，不让地址栏把页面带进脏状态。
 */
import type { LocationQuery, LocationQueryValue } from "vue-router";
import {
  RECON_QUEUE_SEGMENTS,
  type ReconQueueSegment,
  type ReconTaskKey
} from "../constants/reconTasks";
import { DANGLING_STAGES, type DanglingStage } from "./danglingRefEnrichScope";
import { DEFAULT_QUEUE_FILTER, type ReconQueueFilter } from "./reconQueue";

type QueryValue = LocationQueryValue | LocationQueryValue[] | undefined;

/** 本模块管理的 query 键；其余键在写回时原样保留 */
export const WORKBENCH_QUERY_KEYS = [
  "item",
  "stage",
  "task",
  "segment",
  "keyword",
  "batch"
] as const;

const TASKS: readonly ReconTaskKey[] = ["verify", "supplement", "repair"];

export interface WorkbenchQueryState {
  filter: ReconQueueFilter;
  /** 抽屉里选中的队列项 id；null = 没选中 */
  item: string | null;
  /** 域 F 阶段面板（activeStage）；null = 非阶段面板 */
  stage: DanglingStage | null;
}

export interface WorkbenchQueryRestore {
  filter: ReconQueueFilter;
  item: string | null;
  stage: DanglingStage | null;
}

function pick(raw: QueryValue): string {
  const v = Array.isArray(raw) ? raw[0] : raw;
  return v ? String(v) : "";
}

function positiveInt(raw: string): number {
  const n = Number(raw);
  return Number.isInteger(n) && n > 0 ? n : 0;
}

/**
 * 从 query 恢复筛选与选中项；缺省 / 非法值回落默认。
 * 域（`domain`）不在这里解——它走既有 `normalizeDomain`（`?domain=` 入站寻址）。
 */
export function decodeWorkbenchQuery(
  query: LocationQuery
): WorkbenchQueryRestore {
  const filter: ReconQueueFilter = { ...DEFAULT_QUEUE_FILTER };
  const task = pick(query.task) as ReconTaskKey;
  if (TASKS.includes(task)) filter.task = task;
  const segment = pick(query.segment);
  if (RECON_QUEUE_SEGMENTS.some(seg => seg.value === segment)) {
    filter.segment = segment as ReconQueueSegment;
  }
  filter.keyword = pick(query.keyword);
  const batch = positiveInt(pick(query.batch));
  if (batch > 0) filter.batchId = batch;
  const item = pick(query.item);
  const stage = pick(query.stage) as DanglingStage;
  return {
    filter,
    item: item || null,
    stage: DANGLING_STAGES.includes(stage) ? stage : null
  };
}

/** 把状态写进 query：默认值不写、未知键保留 */
export function encodeWorkbenchQuery(
  state: WorkbenchQueryState,
  base: LocationQuery = {}
): LocationQuery {
  const next: LocationQuery = { ...base };
  for (const key of WORKBENCH_QUERY_KEYS) delete next[key];
  if (state.item) next.item = state.item;
  if (state.stage) next.stage = state.stage;
  const { filter } = state;
  if (filter.task !== DEFAULT_QUEUE_FILTER.task) next.task = filter.task;
  if (filter.segment !== DEFAULT_QUEUE_FILTER.segment) {
    next.segment = filter.segment;
  }
  if (filter.keyword.trim()) next.keyword = filter.keyword;
  if (filter.batchId !== DEFAULT_QUEUE_FILTER.batchId) {
    next.batch = String(filter.batchId);
  }
  return next;
}

/** 两个 query 是否等价（按值不按引用；数组取首值，与 pick 同口径） */
export function sameWorkbenchQuery(
  a: LocationQuery,
  b: LocationQuery
): boolean {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const key of keys) {
    if (pick(a[key]) !== pick(b[key])) return false;
  }
  return true;
}
