// 同步导入的状态机（#3328）：范围 → 预览勾选 → 结果。
//
// 为什么从弹窗搬成 composable 而不是继续写在 .vue 里：这三个步骤的状态（模式、
// 区间、预览行、勾选集合、分页、提交结果）要跨三个子组件共享，写在页面里会让
// 页面既管布局又管请求；而 `check_vue_size.mjs` 的 400 行闸门也不允许把表格逻辑
// 再塞回去。搬出来之后，页面只负责「哪一步渲染什么」。
//
// 与导入页（/inventory/investment/import）的 wizard **刻意不共用**：那边的预览行是
// 文件解析产物（含编辑态/合并行/补价草稿），提交走 `/importers/confirm/`；这里是
// 后端算好的 `McpFlowRow`，提交走 `/flows/commit/`。两套行结构硬揉在一起，会让
// 那条已经跑了 34 处测试的核心链路多一个分支（理由详见 #3328 卡面）。

import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import {
  commitMcpFlows,
  fetchMcpFlowOptions,
  refreshMcpFlowDetail,
  type McpFlowCommitResult,
  type McpFlowPolicy,
  type McpFlowPreview
} from "@/api/mcp";
import { errorMessageOf } from "@/utils/errorMessage";
import { isMcpAuthError } from "@/views/mcp-connections/mcpServices";
import type { KeyedFlowRow } from "../mcpFlowTypes";
import { useFlowPreviewTask } from "./useFlowPreviewTask";
import {
  defaultCheckedKeys,
  isImportable,
  keyFlowRows,
  pickedRows,
  togglePageKeys,
  toggleRowKey
} from "../mcpFlowSelection";

export type FlowMode = "history" | "opening";

/** 每页行数：上游一年 492 行，50 行一页既能看清也不会把浏览器拖慢 */
export const PAGE_SIZE = 50;

/** 本页需要的入口参数（从对账页或连接页带过来，缺一不可） */
export interface FlowImportTarget {
  provider: string;
  account: { group: string; id: string };
  accountName: string;
  ledgerId: number;
}

export function useFlowImport(currentTarget: () => FlowImportTarget | null) {
  /** 0 = 选范围，1 = 预览勾选，2 = 结果 */
  const step = ref(0);
  const mode = ref<FlowMode>("history");
  const range = ref<[string, string] | null>(null);
  const loading = ref(false);
  const committing = ref(false);
  const preview = ref<McpFlowPreview | null>(null);
  /** 账本导入方式策略（后端唯一真相）：决定默认方式与是否列期初建仓 */
  const policy = ref<McpFlowPolicy | null>(null);
  const policyLoading = ref(false);
  const policyError = ref("");
  let policySeq = 0;
  const checked = ref<Set<string>>(new Set());
  const page = ref(1);
  /** 预览表只显示本次已选（将写入账本）的行；默认关，避免漏勾新增行 */
  /** 表格筛选：全部 / 只看已选导入 / 只看无法导入。默认全部。 */
  type FlowViewFilter = "all" | "selected" | "error";
  const viewFilter = ref<FlowViewFilter>("all");
  const result = ref<McpFlowCommitResult | null>(null);
  const errorText = ref("");
  const authFailed = ref(false);
  /** 正在手动重拉详情的行 key（同一时刻抽屉里只有一笔） */
  const refreshingKey = ref("");
  /** 最近一次重拉成功的行 key：抽屉据此关闭，避免展示已被替换的旧错误行 */
  const refreshedKey = ref("");

  /**
   * 读账本策略并把默认方式对齐过来。
   *
   * 为什么不在页面里猜账本是否为空：全清仓账本没有持仓但有满页流水，猜成
   * 「空账本」就会把期初建仓写进去；策略接口与后端 preview/commit 硬闸同源。
   */
  async function loadPolicy(): Promise<void> {
    const target = currentTarget();
    if (!target) {
      policy.value = null;
      policyError.value = "";
      return;
    }
    const seq = ++policySeq;
    policyLoading.value = true;
    policyError.value = "";
    try {
      const response = await fetchMcpFlowOptions(target.ledgerId);
      if (seq !== policySeq) return;
      policy.value = response.data;
      mode.value = response.data.default_mode;
    } catch (error) {
      if (seq !== policySeq) return;
      policy.value = null;
      policyError.value =
        errorMessageOf(error) || "账本状态读取失败，请稍后重试";
    } finally {
      if (seq === policySeq) policyLoading.value = false;
    }
  }

  watch(
    currentTarget,
    target => {
      if (!target) {
        policy.value = null;
        policyError.value = "";
        return;
      }
      void loadPolicy();
    },
    { immediate: true }
  );

  const keyedRows = computed(() => keyFlowRows(preview.value?.rows ?? []));

  /** 过滤只作用于展示与分页，不改变勾选集合——取消勾选才真正移出导入清单 */
  const visibleRows = computed(() => {
    if (viewFilter.value === "selected")
      return keyedRows.value.filter(row => checked.value.has(row._key));
    if (viewFilter.value === "error")
      return keyedRows.value.filter(row => Boolean(row.error));
    return keyedRows.value;
  });

  const pageRows = computed(() =>
    visibleRows.value.slice(
      (page.value - 1) * PAGE_SIZE,
      page.value * PAGE_SIZE
    )
  );

  const pageCount = computed(() =>
    Math.max(Math.ceil(visibleRows.value.length / PAGE_SIZE), 1)
  );

  const checkedRows = computed(() =>
    pickedRows(keyedRows.value, checked.value)
  );

  function resetSelection(): void {
    checked.value = defaultCheckedKeys(preview.value?.rows ?? []);
    viewFilter.value = "all";
    page.value = 1;
  }

  /** 切换筛选时回到第一页，否则会停在新视图不存在的页码上 */
  function setViewFilter(value: FlowViewFilter): void {
    viewFilter.value = value;
    page.value = 1;
  }

  // 异步预览：建任务 → 轮询进度 → 拿结果。任务落后端，刷新/离开页面不丢结果；
  // 等待期间按钮旁的进度条显示「已拉 N / M 条」，不再白屏干等到 60s 超时假失败。
  const previewTask = useFlowPreviewTask();

  /** 真正发一次预览请求（建任务 + 轮询），返回后端算好的行。
   *
   * 抽出这一层是为了让「重拉单笔详情」也能复用同一条管道：刷新成功后必须重跑
   * 预览而不是在前端就地换一行——映射/指纹/本地判重/稳定 key 全在后端算，就地
   * 拼行会让勾选 key 与 counts 悄悄失去一致性。
   */
  async function runPreview(): Promise<McpFlowPreview> {
    const target = currentTarget();
    if (!target || !policy.value)
      throw new Error("缺少连接或账本策略，无法预览");
    // 固定方式（非空账本只有历史流水）以策略为准，不信任残留的本地 mode
    const requestMode: FlowMode = policy.value.modes.includes(mode.value)
      ? mode.value
      : policy.value.default_mode;
    mode.value = requestMode;
    return previewTask.run({
      provider: target.provider,
      account: target.account,
      account_name: target.accountName,
      ledger_id: target.ledgerId,
      mode: requestMode,
      start: range.value?.[0],
      end: range.value?.[1]
    });
  }

  /** 拉一次预览（**不写库**）。成功即进第 2 步。 */
  async function load(): Promise<void> {
    if (!currentTarget() || !policy.value) return;
    loading.value = true;
    errorText.value = "";
    authFailed.value = false;
    try {
      preview.value = await runPreview();
      resetSelection();
      step.value = 1;
    } catch (error) {
      authFailed.value = isMcpAuthError(error);
      errorText.value = authFailed.value
        ? "连接授权已失效，需要重新授权后再拉取。"
        : errorMessageOf(error) || "流水拉取失败，请稍后重试";
    } finally {
      loading.value = false;
    }
  }

  /**
   * 错误行抽屉里的「重新拉取这条」：单笔绕过负缓存重拉，成功覆盖详情缓存后重跑
   * 预览，让这一行按新详情重新映射/判重。返回 ok=false + 文案时抽屉原样展示原因。
   *
   * 重跑预览后勾选要按**新行**重算，不能照搬旧集合：刷新那行从「无法导入」变成
   * 可导入后本来该默认勾上，若沿用旧集合就成了「7 笔可导入、已选 0 笔」。做法是
   * 用 defaultCheckedKeys 给新预览打底（勾上所有新增可导入行），再并回用户此前
   * 手动勾的「本地已有」行——它们的 key 没变、仍是新预览里的可导入行。
   * 筛选与页码保留，避免用户正在看「只看无法导入」时被弹回第一页。
   */
  async function refreshDetail(
    row: KeyedFlowRow
  ): Promise<{ ok: boolean; message: string }> {
    const target = currentTarget();
    const trade = row.raw;
    if (!target) return { ok: false, message: "缺少连接信息，无法重新拉取" };
    if (target.provider !== "ttfund")
      return { ok: false, message: "当前连接不支持单笔详情重拉" };
    if (!trade?.tradeId)
      return { ok: false, message: "这一行没有上游交易号，无法重新拉取" };

    refreshingKey.value = row._key;
    refreshedKey.value = "";
    try {
      const response = await refreshMcpFlowDetail(target.provider, trade);
      const { detail, error } = response.data;
      if (!detail) {
        const message = error || "上游仍未返回详情，请稍后再试";
        ElMessage.warning(message);
        return { ok: false, message };
      }
      // 覆盖缓存已生效 → 重跑预览刷新这一行
      const keptChecked = new Set(checked.value);
      const keptFilter = viewFilter.value;
      const keptPage = page.value;
      const next = await runPreview();
      preview.value = next;
      // 新预览打底：所有「新增可导入」行默认勾上（含刚修好的那行）；再并回用户
      // 此前手动勾选、且在新预览里仍可导入的行。失效的旧 key 自然丢弃。
      const nextKeyed = keyFlowRows(next.rows);
      const importableKeys = new Set(
        nextKeyed.filter(isImportable).map(r => r._key)
      );
      const merged = defaultCheckedKeys(next.rows);
      for (const key of keptChecked) {
        if (importableKeys.has(key)) merged.add(key);
      }
      checked.value = merged;
      viewFilter.value = keptFilter;
      page.value = keptPage;
      refreshedKey.value = row._key;
      ElMessage.success("已重新拉取，这一行已更新");
      return { ok: true, message: "已重新拉取，这一行已更新" };
    } catch (error) {
      authFailed.value = isMcpAuthError(error);
      const message = authFailed.value
        ? "连接授权已失效，需要重新授权后再拉取。"
        : errorMessageOf(error) || "重新拉取失败，请稍后重试";
      ElMessage.error(message);
      return { ok: false, message };
    } finally {
      refreshingKey.value = "";
    }
  }

  /** 离开本页时停止轮询（任务继续在后端跑，不会丢结果）。 */
  function stopPolling(): void {
    previewTask.stop();
  }

  function toggleRow(row: KeyedFlowRow): void {
    checked.value = toggleRowKey(checked.value, row);
  }

  function togglePage(value: boolean): void {
    checked.value = togglePageKeys(checked.value, pageRows.value, value);
  }

  /** 提交勾选的行。成功后进第 3 步，并把预览置空（结果页不再显示旧表格）。 */
  async function commit(): Promise<void> {
    const target = currentTarget();
    const rows = checkedRows.value;
    if (!target || !rows.length) return;
    committing.value = true;
    errorText.value = "";
    authFailed.value = false;
    try {
      const response = await commitMcpFlows(target.provider, rows);
      result.value = response.data;
      step.value = 2;
      // 写库后账本不再是空账本：刷新策略，避免「再导一批」还挂着期初建仓
      void loadPolicy();
    } catch (error) {
      authFailed.value = isMcpAuthError(error);
      errorText.value = authFailed.value
        ? "连接授权已失效，需要重新授权后再导入。"
        : errorMessageOf(error) || "导入失败，请稍后重试";
    } finally {
      committing.value = false;
    }
  }

  /** 从结果页「再导一批」：回到范围步，保留上一次的模式与区间（多数人接着导同一段） */
  function restart(): void {
    preview.value = null;
    checked.value = new Set();
    result.value = null;
    viewFilter.value = "all";
    page.value = 1;
    step.value = 0;
    void loadPolicy();
  }

  return {
    step,
    mode,
    range,
    loading,
    committing,
    /** 预览拉取进度（详情条数），供范围步的进度条显示 */
    previewDone: previewTask.done,
    previewTotal: previewTask.total,
    preview,
    policy,
    policyLoading,
    policyError,
    loadPolicy,
    checked,
    page,
    viewFilter,
    pageRows,
    pageCount,
    visibleTotal: computed(() => visibleRows.value.length),
    checkedRows,
    result,
    errorText,
    authFailed,
    load,
    refreshDetail,
    refreshingKey,
    refreshedKey,
    stopPolling,
    commit,
    restart,
    toggleRow,
    togglePage,
    setViewFilter
  };
}
