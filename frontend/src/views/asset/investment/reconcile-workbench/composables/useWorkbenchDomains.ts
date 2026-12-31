import { errorMessageOf } from "@/utils/errorMessage";
import { ref, computed, h } from "vue";
import { ElButton, ElMessage, ElMessageBox } from "element-plus";
import {
  runReconciliation,
  getReconciliationFreshness,
  listDiscrepancies,
  ignoreDiscrepancy,
  undoIgnoreDiscrepancy,
  applyAdjustment,
  listGhostDuplicates,
  listGhostDuplicateIgnores,
  ignoreGhostDuplicate,
  undoGhostDuplicateIgnoreById,
  listDividendTaxPending,
  listDanglingRefs,
  listMislinkedRefs,
  listUnownedRefs,
  listOrphanLedgers,
  getShareIntegrity,
  getDividendBuyEvidence,
  previewDividendRecompute,
  recomputeDividendEvidence,
  undoDividendRecompute as undoDividendRecomputeApi,
  listSettleClearedHistory,
  undoSettleCleared,
  type DanglingRefList,
  type OrphanLedgerList,
  type DividendTaxPendingItem,
  type DiscrepancyItem,
  type GhostDuplicateGroupItem,
  type GhostDuplicateIgnore,
  type GhostDuplicateTxn,
  type ShareIntegrityItem,
  type DividendEvidenceItem,
  type SettleClearedHistoryItem
} from "@/api/reconciliation";
import { deleteTransaction } from "@/api/transaction";

import {
  getEaccountReconciliation,
  type ReconciliationItem
} from "@/api/eaccount";
import { useEaccountActions } from "@/components/EaccountReconcilePanel/useActions";
import type { Acting } from "@/components/EaccountReconcilePanel/model";
import { useReconDraft } from "@/composables/useReconDraft";
import { mergeDanglingLists } from "../utils/danglingRefMerge";
import { withoutRebuildOnly } from "../utils/rebuildOnly";
import {
  buildRecomputePayload,
  recomputeResultMessage
} from "../utils/adjustmentPayload";
import { formatDate } from "@/utils/date";
import {
  reconMoney,
  reconQuantity,
  reconTradeDate
} from "../utils/reconDisplay";
import {
  buildClearSharePayload,
  clearShareConfirmText,
  clearShareResultText
} from "../utils/clearSharePayload";
import { ignoredToastText } from "../utils/ignoreAction";
import { ACTION_RISK_HINTS } from "../utils/reconLabels";
import {
  SNAPSHOT_STALE_MS,
  formatSnapshotTime,
  useWorkbenchSnapshot
} from "./useWorkbenchSnapshot";

/**
 * 对账中心三域数据与操作（#980 拆分自 index.vue 的 composables/ 步骤，零行为变更）
 *
 * - 域 B：持仓快照差异（discrepancies）加载 / 运行对账 / 忽略 / 就地补充后的刷新；
 * - 域 A：E账户对账（eaccount）加载 / 归因覆盖 / 忽略；
 * - 待入库草稿计数（只读）：域 C / 域 A 草稿的行数之和，仅用于提示「去导入页核对」。
 *
 * 三域动作存在交叉调用（确认入库后须同时刷新域 A/B/C），故合并为单一 composable，
 * 避免为消除表面耦合而引入回调注入的间接层（抽象克制原则 §3.5）。
 */
export function useWorkbenchDomains() {
  /**
   * 待入库草稿计数（只读）。
   *
   * 2026-12-08 起对账中心不再确认入库：AI 识别与文件导入共用按域分槽的草稿
   * （`recon-draft:C` / `recon-draft:A`），这里只统计「有多少行还没提交」，
   * 具体核对与入库一律去导入向导 Step 2。
   */
  const { getDraft } = useReconDraft();
  const pendingDraftCount = ref(0);

  /** 差异数据 */
  const discs = ref<DiscrepancyItem[]>([]);
  const loading = ref(false);
  const running = ref(false);

  /** 域 D：跨账本重复交易（#2151）——未忽略组 + 已忽略清单 */
  const ghostGroups = ref<GhostDuplicateGroupItem[]>([]);
  const ghostIgnored = ref<GhostDuplicateIgnore[]>([]);
  const ghostLoading = ref(false);
  const ghostDeletingId = ref<number | null>(null);
  const ghostUndoingId = ref<number | null>(null);

  /** 域 E：红利税待办（#541）——粒度是「一笔分红」，每行要么该核对、要么比例异常 */
  const taxItems = ref<DividendTaxPendingItem[]>([]);
  const taxTotalCents = ref(0);
  /** 其中「待核对」的笔数（比例异常的项不算待核对，但仍列出来供核对） */
  const taxPendingCount = ref(0);
  /** 按制度暂不扣税（未卖出）的笔数：不进待办，只在列表底部折叠说明 */
  const taxDeferredCount = ref(0);
  /** 依法免税（已卖出且持股超一年）的笔数 */
  const taxExemptCount = ref(0);
  const taxLoading = ref(false);

  /** 域 A：E账户对账数据（P2 迁入） */
  const eItems = ref<ReconciliationItem[]>([]);
  const eLoading = ref(false);

  /** 域 F：悬空引用（#2866）——只读取数的分组 + 汇总；预览/回补/撤销内聚在修复弹窗 */
  const danglingRefs = ref<DanglingRefList | null>(null);
  const danglingLoading = ref(false);
  /** #3962：最近补建的已清仓持仓（复用 adjustment_logs，关闭弹窗后仍可撤销） */
  const settleHistory = ref<SettleClearedHistoryItem[]>([]);
  const settleUndoingLogId = ref<number | null>(null);

  /** 域 G：缺账本孤儿流水（#2875）——只读取数的分组 + 汇总；回填/撤销内聚在回填弹窗 */
  const orphanLedgers = ref<OrphanLedgerList | null>(null);
  const orphanLoading = ref(false);

  /** #3135：份额被流水反证的持仓（只读扫描）。与对账收尾报数同源，单独一条线索：
   *  用户不点「运行对账」也能在打开页面时看见「账上还有份额、流水已经卖掉」。 */
  const shareItems = ref<ShareIntegrityItem[]>([]);
  const shareLoading = ref(false);

  /** 分红记账证据缺口（2026-12-18）：缺买入流水 / 分红记在买入之前。只读扫描。 */
  const dividendEvidenceItems = ref<DividendEvidenceItem[]>([]);
  const dividendEvidenceLoading = ref(false);
  /** 已重算过的持仓 → log_id，供面板显示「撤销上次重算」入口。 */
  const dividendRecomputeLogs = ref<Record<number, number>>({});
  /** 正在处理（重算 / 撤销）的持仓 id。 */
  const dividendBusyIds = ref<number[]>([]);

  /**
   * 每个 loader 的失败原因。旧实现清一色 `catch { 置空 }`，网络挂了和「真的没有待办」
   * 渲染得一模一样，用户会以为账已经对完了。这里只记原因、不改返回类型：
   * 数据仍置空，由页面层的 `ReconStatusState` 把它显示成可重试的失败态。
   */
  const loadErrors = ref<Record<string, string>>({});

  function clearError(key: string): void {
    if (loadErrors.value[key]) {
      const next = { ...loadErrors.value };
      delete next[key];
      loadErrors.value = next;
    }
  }

  function markError(
    key: string,
    reason = "数据没能加载，检查网络后重试"
  ): void {
    loadErrors.value = { ...loadErrors.value, [key]: reason };
  }

  /* ────────────────────────── 首屏快照（#3963） ────────────────────────── */

  const snapshot = useWorkbenchSnapshot();
  /** 首屏是否由缓存快照撑起来 */
  const snapshotServed = ref(false);
  /** 快照的写入时间（数据自带的权威时间戳，判「旧不旧」只能看它） */
  const snapshotSavedAt = ref<number | null>(null);
  /** 是否已经有过一次「全部 loader 都成功」的刷新——只有成功过才谈得上数据是新的 */
  const refreshedOk = ref(false);

  /**
   * 「正在刷新」的唯一算式。原先页面层另外拼了一份同样的八个或运算，
   * 两处各算一遍 ⇒ 新增一个 loader 时必然只改到一处。
   */
  const refreshing = computed(
    () =>
      loading.value ||
      eLoading.value ||
      ghostLoading.value ||
      taxLoading.value ||
      danglingLoading.value ||
      orphanLoading.value ||
      shareLoading.value ||
      dividendEvidenceLoading.value
  );

  /**
   * 快照是否已经旧到不该用来写（阈值见 `SNAPSHOT_STALE_MS`）。
   *
   * 写成函数而不是纯 computed：`Date.now()` 不是响应式的，算一次就冻住——
   * 页面开着不动四十分钟后「陈旧」不会自己变真，而写入口的闸门必须按点击那一刻算。
   * computed 只服务界面（按钮态 / 提示），真正拦住写在 `guardWrite()`。
   */
  function isSnapshotStale(): boolean {
    return (
      snapshotSavedAt.value != null &&
      Date.now() - snapshotSavedAt.value > SNAPSHOT_STALE_MS
    );
  }
  const snapshotStale = computed(isSnapshotStale);

  /**
   * **读可以，写不许。** 三条，缺一条都会漏：
   *
   * 1. 还在刷 ⇒ 拦。点下去的一瞬间数据可能被替换，确认弹窗里报的数与落账用的数会打架；
   * 2. 刷新失败过、且快照已陈旧 ⇒ 拦。这是最容易出事的一支：手里是几小时前的队列，
   *    而「刷新结束就放开」的写法恰好会在这里放行；
   * 3. 刷新成功过 ⇒ 不因陈旧而拦（数据就是服务端的）。
   *
   * 为什么不用更简单的「拦住直到刷新成功」：某个 loader 长期失败（坏数据 / 权限）时，
   * 用户会永远写不了对账，而其余域明明是好的。按年龄判能自己走出来。
   */
  const writesBlocked = computed(
    () =>
      snapshotServed.value &&
      (refreshing.value || (!refreshedOk.value && snapshotStale.value))
  );

  /**
   * 刷新失败且仍在展示旧快照时的提示串（给页面顶部横幅）。
   *
   * 必须把**数据时间**说出来：只说「刷新失败」，用户看到一屏数字无从判断旧到什么程度，
   * 而这正是他决定要不要先重试的依据。
   */
  const snapshotNotice = computed(() => {
    if (!snapshotServed.value || refreshedOk.value) return "";
    const at = formatSnapshotTime(snapshotSavedAt.value);
    if (!at) return "当前显示的是上次的数据，还没刷新成功。";
    return `当前显示的是 ${at} 的数据，刷新没成功。`;
  });

  /** 写操作入口的统一闸门：命中时给一次提示并返回 true（调用方直接 return） */
  let lastBlockHintAt = 0;
  function guardWrite(): boolean {
    // 点击那一刻重算陈旧度：页面开着不动很久时，computed 里的时间会停在打开那刻
    const blocked =
      writesBlocked.value ||
      (snapshotServed.value && !refreshedOk.value && isSnapshotStale());
    if (!blocked) return false;
    const now = Date.now();
    // 连点 / 批量动作会连着触发多个入口，3 秒内只提示一次，避免提示刷屏
    if (now - lastBlockHintAt > 3000) {
      lastBlockHintAt = now;
      ElMessage.warning("正在核对最新数据，稍候再操作");
    }
    return true;
  }

  /** 把快照灌回各 ref；结构对不上就当没有（不猜、不部分恢复） */
  async function restoreSnapshot(): Promise<void> {
    // 缓存层自己已经吞掉异常，这里再兜一层：读快照失败绝不能连带首屏一起失败
    let snap: Awaited<ReturnType<typeof snapshot.load>> = null;
    try {
      snap = await snapshot.load();
    } catch {
      snap = null;
    }
    if (!snap) return;
    const d = snap.data;
    discs.value = d.discs ?? [];
    eItems.value = d.eItems ?? [];
    ghostGroups.value = d.ghostGroups ?? [];
    ghostIgnored.value = d.ghostIgnored ?? [];
    taxItems.value = d.taxItems ?? [];
    taxTotalCents.value = d.taxTotals?.totalCents ?? 0;
    taxPendingCount.value = d.taxTotals?.pendingCount ?? 0;
    taxDeferredCount.value = d.taxTotals?.deferredCount ?? 0;
    taxExemptCount.value = d.taxTotals?.exemptCount ?? 0;
    danglingRefs.value = d.danglingRefs ?? null;
    orphanLedgers.value = d.orphanLedgers ?? null;
    shareItems.value = d.shareItems ?? [];
    dividendEvidenceItems.value = d.dividendEvidenceItems ?? [];
    pendingDraftCount.value = d.pendingDraftCount ?? 0;
    snapshotSavedAt.value = snap.savedAt ?? null;
    snapshotServed.value = true;
  }

  /**
   * 落盘当前快照。
   *
   * **有 loader 失败就不写**：半截数据（某域被 `catch` 置空）落进缓存，下次首屏
   * 会把它当「上次的真相」渲染出来，比慢一点更糟。
   */
  async function saveSnapshot(): Promise<void> {
    if (!refreshedOk.value) return;
    try {
      await snapshot.save({
        discs: discs.value,
        eItems: eItems.value,
        ghostGroups: ghostGroups.value,
        ghostIgnored: ghostIgnored.value,
        taxItems: taxItems.value,
        taxTotals: {
          totalCents: taxTotalCents.value,
          pendingCount: taxPendingCount.value,
          deferredCount: taxDeferredCount.value,
          exemptCount: taxExemptCount.value
        },
        danglingRefs: danglingRefs.value,
        orphanLedgers: orphanLedgers.value,
        shareItems: shareItems.value,
        dividendEvidenceItems: dividendEvidenceItems.value,
        pendingDraftCount: pendingDraftCount.value
      });
    } catch {
      // 缓存写失败不影响页面：下一次进页面只是又要等一遍取数
    }
  }

  /** 按 loader 键重试，不整页重跑七个接口 */
  async function reload(key: string): Promise<void> {
    const loaders: Record<string, () => Promise<void>> = {
      discrepancies: loadDiscrepancies,
      eaccount: loadEAccount,
      ghost: loadGhostDuplicates,
      tax: loadDividendTax,
      dangling: async () => {
        await Promise.all([loadDanglingRefs(), loadSettleHistory()]);
      },
      orphan: loadOrphanLedgers,
      shareIntegrity: loadShareIntegrity,
      dividendEvidence: loadDividendEvidence,
      candidates: loadPendingDraft,
      trail: reloadAfterTrailChange,
      // 重建持仓（单组 / 批量）同样改了持仓行与流水归属 ⇒ 必须与「轨迹改动」
      // 走同一条重算路径：域 B 的差异是算出来落库的，只重拉 dangling 会让
      // 刚修好的孤儿差异继续挂在核对差异里。
      rebuilt: reloadAfterTrailChange
    };
    await (loaders[key] ?? loadAll)();
  }

  /**
   * 抽屉「投资轨迹」编辑 / 删除流水后的刷新（reload("trail")）。
   *
   * 写路径只重算持仓；域 B 的差异是**算出来落库**的——GET /discrepancies/
   * 只读 stored 行（`reconciliation_query.list_active_discrepancies`），
   * 只重拉清单数字不会变，必须先跑一次域 B 对账再拉。域 A / D / E / F 是
   * 实时派生扫描，重拉即拿到重算后的结果。对账失败要显式报出来，
   * 不许把「数字还是上一轮的」静默降级成成功。
   */
  async function reloadAfterTrailChange(): Promise<void> {
    try {
      await runReconciliation("B");
    } catch (e) {
      ElMessage.error(
        errorMessageOf(e) || "对账没跑成，差异数字还是上一轮结果"
      );
    }
    await Promise.all([
      loadDiscrepancies(),
      loadEAccount(),
      loadGhostDuplicates(),
      loadDividendTax(),
      loadDanglingRefs(),
      loadSettleHistory(),
      loadShareIntegrity(),
      loadDividendEvidence()
    ]);
  }

  /**
   * 首屏「按需补跑」域 B：仅在数据晚于上次对账时跑一次。返回是否真的跑了。
   *
   * 返回值只服务 `loadAll` 的时序：并行化之后，跑过 B 就要在它完成时**再拉一次**
   * 差异清单（否则首屏拿到的仍是补跑前那一份）。
   *
   * 不无条件跑：`reconciliation_runs` 没有清理策略，每次打开都跑会让记录线性膨胀。
   * 也不静默降级：补跑失败必须报出来，否则用户以为看到的是最新结果。
   */
  async function ensureReconciliationFresh(): Promise<boolean> {
    try {
      const res = await getReconciliationFreshness();
      if (!res.data?.stale) return false;
      await runReconciliation("B");
      return true;
    } catch (e) {
      ElMessage.error(
        errorMessageOf(e) || "对账没跑成，差异数字还是上一轮结果"
      );
      return false;
    }
  }

  /**
   * 首屏与「全部重试」用。
   *
   * 顺序（#3963）：
   * 1. 先把上次快照灌进各 ref——有缓存时这一瞬间列表就出来了，不再整屏转圈；
   * 2. **并行**发 freshness 与全部 loader。原先 `await ensureReconciliationFresh()`
   *    串在十个请求前面，等于让「要不要补跑」这一个判断挡住整页首屏；
   * 3. freshness 真跑了域 B 时，差异清单再拉一次（第一次拉的是补跑前的结果）；
   * 4. 全部完成后落快照。任何 loader 失败都在 `saveSnapshot` 里被拦住，不写半截数据。
   */
  async function loadAll(): Promise<void> {
    await restoreSnapshot();
    const [ranRun] = await Promise.all([
      ensureReconciliationFresh(),
      loadDiscrepancies(),
      loadEAccount(),
      loadGhostDuplicates(),
      loadDividendTax(),
      loadDanglingRefs(),
      loadSettleHistory(),
      loadOrphanLedgers(),
      loadShareIntegrity(),
      loadDividendEvidence(),
      loadPendingDraft()
    ]);
    if (ranRun) await loadDiscrepancies();
    // 「刷新成功」只看全量 loader 的结果：任何一域失败，手里的数据就是拼出来的
    refreshedOk.value = Object.keys(loadErrors.value).length === 0;
    await saveSnapshot();
  }

  /**
   * 剔除「唯一入口在修正数据」的差异（见 `utils/rebuildOnly`）。
   *
   * 一条 orphan 差异若已被域 F 的悬空组覆盖，它在核对差异里的「补充这笔」必然在最后一步
   * 失败（持仓行不存在），唯一的修法是修正数据的「按流水重建持仓」。两个入口里一个是
   * 死路，就不该存在——同一条数据只留能修的那一个。
   *
   * 这里与队列（`utils/reconQueue` 的 `buildReconQueue`）用**同一个纯函数**，
   * 保证「列表条数 / 域角标 / 队列项」不会各数一遍。
   */
  const visibleDiscs = computed(() =>
    withoutRebuildOnly(discs.value, danglingRefs.value)
  );

  /** 域 B 差异：仅展示待处理（pending）行，使下方表格与顶部「待裁决差异」口径一致（#1259） */
  const bDiscs = computed(() =>
    visibleDiscs.value.filter(d => d.domain === "B" && d.status === "pending")
  );

  /** 域 C 差异：导入后自动对账产出的孤儿持仓（有仓位、没有对应流水）。
   *  后端域 C 目前只做孤儿检测、不做数量比对（`reconciliation_service.py` §6.2），
   *  所以这里拿到的 `discrepancy_type` 只会是 `orphan`。 */
  const cDiscs = computed(() =>
    visibleDiscs.value.filter(d => d.domain === "C" && d.status === "pending")
  );

  /** 全局待处理总数，仅用于 Banner 提醒（不要求与单表对齐） */
  const totalPending = computed(() => {
    const fromDiscs = visibleDiscs.value.filter(
      d => d.status === "pending"
    ).length;
    const fromE = eItems.value.filter(i => i.status === "pending").length;
    // 域 D/E 是实时派生扫描，不进 discrepancies 表，单独计数
    return fromDiscs + fromE + ghostGroups.value.length + taxItems.value.length;
  });
  /** 数据日期：最近一次差异的 updated_at 或今日 */
  const dataDateLabel = computed(() => {
    const t = discs.value
      .map(d => d.updated_at)
      .filter(Boolean)
      .sort()
      .pop();
    return t ? formatDate(t) : "—";
  });

  /** 是否有待处理差异（Banner 显示条件，用全局总数判断） */
  const hasPending = computed(() => totalPending.value > 0);

  /** 各域待处理 / 已忽略计数（域 A 来自 E账户链路 eItems，域 B/C 来自 discrepancies discs），
   *  用于顶部指标与 Tab 角标，使统计口径与用户当前可见域一致（#1259） */
  function domainPending(key: string): number {
    if (key === "A")
      return eItems.value.filter(i => i.status === "pending").length;
    // 域 D 不走 discrepancies 表（它是实时派生扫描），待处理数即未忽略的组数
    if (key === "D") return ghostGroups.value.length;
    // 域 E 同理：待办项实时派生，没有「已忽略」概念（记完税即自然消失）
    if (key === "E") return taxItems.value.length;
    // 域 F 是只读扫描，待处理数即悬空流水总条数（修复后由重拉刷新）
    if (key === "F") return danglingRefs.value?.total ?? 0;
    // 域 G 同理：待处理数即缺账本流水总条数（含 blocked，不能只报可修的那部分——
    // 用户需要知道「还有多少条没归属」，否则 blocked 组会被数字静默吞掉）
    if (key === "G") return orphanLedgers.value?.total ?? 0;
    return visibleDiscs.value.filter(
      d => d.domain === key && d.status === "pending"
    ).length;
  }
  function domainIgnored(key: string): number {
    if (key === "A")
      return eItems.value.filter(i => i.status === "ignored").length;
    if (key === "D") return ghostIgnored.value.length;
    if (key === "E" || key === "F" || key === "G") return 0;
    return visibleDiscs.value.filter(
      d => d.domain === key && d.status === "ignored"
    ).length;
  }

  /** 统计待入库草稿行数（域 C 交易 + 域 A 持仓） */
  async function loadPendingDraft(): Promise<void> {
    try {
      const [c, a] = await Promise.all([getDraft("C"), getDraft("A")]);
      pendingDraftCount.value = (c?.rows.length ?? 0) + (a?.rows.length ?? 0);
      clearError("candidates");
    } catch {
      pendingDraftCount.value = 0;
      markError("candidates", "草稿没能读取，重试一次即可继续");
    }
  }

  /** 加载差异列表 */
  async function loadDiscrepancies(): Promise<void> {
    loading.value = true;
    try {
      const res = await listDiscrepancies();
      discs.value = res.data ?? [];
      clearError("discrepancies");
    } catch {
      discs.value = [];
      markError("discrepancies", "差异列表没能加载，检查网络后重试");
    } finally {
      loading.value = false;
    }
  }

  /**
   * 加载「份额被流水反证」的持仓（#3135）。
   *
   * 失败置空 + 记原因：这一块是解释性线索，不是首屏主体，一次超时不该把工作台带崩；
   * 但也不能静默——`loadErrors` 会让页面顶部的重试条出现。
   */
  async function loadShareIntegrity(): Promise<void> {
    shareLoading.value = true;
    try {
      const res = await getShareIntegrity();
      shareItems.value = res.data?.items ?? [];
      clearError("shareIntegrity");
    } catch {
      shareItems.value = [];
      markError("shareIntegrity", "份额自洽检查没能加载，检查网络后重试");
    } finally {
      shareLoading.value = false;
    }
  }

  /** 加载分红记账证据缺口（只读）。失败置空 + 记原因，与份额自洽面板同口径。 */
  async function loadDividendEvidence(): Promise<void> {
    dividendEvidenceLoading.value = true;
    try {
      const res = await getDividendBuyEvidence();
      dividendEvidenceItems.value = res.data?.items ?? [];
      clearError("dividendEvidence");
    } catch {
      dividendEvidenceItems.value = [];
      markError("dividendEvidence", "分红证据检查没能加载，检查网络后重试");
    } finally {
      dividendEvidenceLoading.value = false;
    }
  }

  /**
   * 重算分红：补完买入流水后，清除按错误份额自动记的现金分红。
   *
   * 先拉预览给用户看「会清掉哪几笔」，二次确认后才写；只清自动 job 的现金分红，
   * 不碰送股 / 红利再投 / 配股 / 红利税。成功后记下 log_id 供「撤销上次重算」，
   * 并整页重拉（重算改的是流水，份额自洽 / 差异卡都随之变化）。
   */
  async function recomputeDividend(item: DividendEvidenceItem): Promise<void> {
    // 快照态闸门：数据可能是几小时前的，写下去无法撤销（见 guardWrite 注释）
    if (guardWrite()) return;
    const pid = item.position_id;
    dividendBusyIds.value = [...dividendBusyIds.value, pid];
    try {
      const preview = await previewDividendRecompute(pid);
      if (!preview.data?.has_buy_flow) {
        ElMessage.warning("这只还没有买入流水，请先到「交易记录」补上再重算");
        return;
      }
      if (!preview.data.total) {
        ElMessage.info("没有需要清除的自动分红流水");
        return;
      }
      const lines = preview.data.to_delete
        .map(
          t =>
            `${t.trade_date ? reconTradeDate(t.trade_date) : "日期未记"} ${reconMoney(t.amount)}`
        )
        .join("\n");
      await ElMessageBox.confirm(
        `将清除「${item.symbol}」按错误份额记的 ${preview.data.total} 笔自动现金分红：\n\n${lines}\n\n` +
          "系统会在下次分红同步时按真实持有重记。清除前的数据可用「撤销上次重算」恢复。",
        `重算分红 · ${item.name || item.symbol}`,
        {
          type: "warning",
          customClass: "recon-dialog",
          confirmButtonText: "清除并重算",
          cancelButtonText: "取消"
        }
      );
      const res = await recomputeDividendEvidence({
        position_id: pid,
        confirm: true
      });
      ElMessage.success(
        `已清除 ${res.data?.deleted ?? 0} 笔错误分红，下次同步按真实持有重记`
      );
      if (res.data?.log_id) {
        dividendRecomputeLogs.value = {
          ...dividendRecomputeLogs.value,
          [pid]: res.data.log_id
        };
      }
      await loadAll();
    } catch (e) {
      // 用户取消确认不报错
      if (e !== "cancel" && e !== "close") {
        ElMessage.error(errorMessageOf(e) || "重算失败，请稍后重试");
      }
    } finally {
      dividendBusyIds.value = dividendBusyIds.value.filter(id => id !== pid);
    }
  }

  /** 撤销一次重算：按快照恢复被清除的分红流水。 */
  async function undoDividendRecompute(
    item: DividendEvidenceItem
  ): Promise<void> {
    // 快照态闸门：数据可能是几小时前的，写下去无法撤销（见 guardWrite 注释）
    if (guardWrite()) return;
    const pid = item.position_id;
    const logId = dividendRecomputeLogs.value[pid];
    if (!logId) return;
    dividendBusyIds.value = [...dividendBusyIds.value, pid];
    try {
      const res = await undoDividendRecomputeApi(logId);
      ElMessage.success(`已恢复 ${res.data?.restored ?? 0} 笔分红流水`);
      const next = { ...dividendRecomputeLogs.value };
      delete next[pid];
      dividendRecomputeLogs.value = next;
      await loadAll();
    } catch (e) {
      ElMessage.error(errorMessageOf(e) || "撤销失败，请稍后重试");
    } finally {
      dividendBusyIds.value = dividendBusyIds.value.filter(id => id !== pid);
    }
  }

  /**
   * 「份额与流水不自洽」面板的一键清仓（按账单把份额改成 0）。
   *
   * 写路径走 applyAdjustment(set, quantity=0) → 后端 `_clear_position_by_bill`：
   * 行保留 + 锚点重置当日 0，净值回填不会复活。recompute 对本面板命中的持仓
   * （净额 ≤ 0）会被后端硬拦，increment 差额恒定，只有 set 0 是合法清仓入口。
   *
   * 刷新走 `reload("rebuilt")` 而不是只重拉面板：set 0 改的是持仓行，域 B 的
   * quantity 差异卡（#128 那类）是算出来落库的，必须先跑一次域 B 对账才会清，
   * 否则面板消失、差异卡还在，用户又被提示一遍（与轨迹编辑同一刷新口径）。
   */
  async function clearShareByBill(item: ShareIntegrityItem): Promise<void> {
    // 快照态闸门：数据可能是几小时前的，写下去无法撤销（见 guardWrite 注释）
    if (guardWrite()) return;
    try {
      await ElMessageBox.confirm(
        clearShareConfirmText(item),
        `按账单清仓 · ${item.name || item.symbol}`,
        {
          type: "warning",
          customClass: "recon-dialog",
          confirmButtonText: "确认已清仓",
          cancelButtonText: "再核对一下",
          confirmButtonClass: "el-button--danger"
        }
      );
    } catch {
      return; // 用户取消
    }
    try {
      await applyAdjustment(buildClearSharePayload(item));
      ElMessage.success(clearShareResultText());
      await reload("rebuilt");
    } catch (e) {
      ElMessage.error(errorMessageOf(e) || "清仓失败，请稍后重试");
    }
  }

  /** 加载域 E：红利税核对（#541）。
   *
   * 返回的是**分诊结果**：`items` 只含真待办（已卖出、持股 ≤1 年、没配上税），
   * `deferred_count` / `exempt_count` 是「按 101 号文此刻不该有税」的两类，
   * 只在表底折叠成一句说明——它们不是待办，列出来这个列表就永远清不完。
   *
   * 这个 GET 顺带幂等写一条站内提醒（`dedup_key` 含分红日，同一笔分红只留一条），
   * 因此它也是「首页消息条能看到这条提醒」的触发点——用户不必专门来对账台，
   * 只要打开过任意一次工作台，铃铛就会有东西。失败静默：本域不是首屏主体，
   * 一次超时不该把整个工作台带崩。 */
  async function loadDividendTax(): Promise<void> {
    taxLoading.value = true;
    try {
      const res = await listDividendTaxPending();
      taxItems.value = res.data?.items ?? [];
      taxTotalCents.value = res.data?.total_cents ?? 0;
      taxPendingCount.value = res.data?.pending_count ?? 0;
      taxDeferredCount.value = res.data?.deferred_count ?? 0;
      taxExemptCount.value = res.data?.exempt_count ?? 0;
      clearError("tax");
    } catch {
      taxItems.value = [];
      taxTotalCents.value = 0;
      taxPendingCount.value = 0;
      taxDeferredCount.value = 0;
      taxExemptCount.value = 0;
      markError("tax", "分红扣税清单没能加载，检查网络后重试");
    } finally {
      taxLoading.value = false;
    }
  }

  /** 加载域 F：悬空引用分组 + 汇总（#2866）。
   *  预览 / 回补 / 撤销是写路径上的三段独立交互，留在修复弹窗里各自调用，
   *  本函数只负责「进页面 / 修复完成后」把只读快照拉回来。失败静默：单个扫描
   *  接口超时不该让整个工作台的其它域一起白屏。
   *
   *  2026-11-13 起同时拉「挂错标的」一组（`/mislinked/`）、2026-11-15 起
   *  再拉「无归属流水」一组（`/unowned/`）并按结构兼容合并：这两类流水都
   *  进不了任何既有修法或视图，不合并就等于把它们藏起来还宣称已经清干净。
   *  合并口径见 `utils/danglingRefMerge`。 */
  async function loadDanglingRefs(): Promise<void> {
    danglingLoading.value = true;
    try {
      const [refs, mislinked, unowned] = await Promise.all([
        listDanglingRefs(),
        listMislinkedRefs(),
        listUnownedRefs()
      ]);
      danglingRefs.value = mergeDanglingLists(
        refs.data ?? null,
        mislinked.data,
        unowned.data
      );
      clearError("dangling");
    } catch {
      danglingRefs.value = null;
      markError("dangling", "交易信息检查没能完成，检查网络后重试");
    } finally {
      danglingLoading.value = false;
    }
  }

  /** 加载「最近补建的已清仓持仓」（#3962）：关闭结果弹窗后仍可找回操作编号并撤销。 */
  async function loadSettleHistory(): Promise<void> {
    try {
      const res = await listSettleClearedHistory();
      settleHistory.value = res.data?.items ?? [];
      clearError("settleHistory");
    } catch {
      settleHistory.value = [];
      markError(
        "settleHistory",
        "最近补建的已清仓持仓没能加载，检查网络后重试"
      );
    }
  }

  async function undoSettleClearedHistory(
    item: SettleClearedHistoryItem
  ): Promise<void> {
    // 快照态闸门：数据可能是几小时前的，写下去无法撤销（见 guardWrite 注释）
    if (guardWrite()) return;
    if (!item.undoable) return;
    settleUndoingLogId.value = item.log_id;
    try {
      await undoSettleCleared(item.log_id);
      ElMessage.success(`已撤销操作 #${item.log_id}，交易已还原到账本`);
    } catch (e) {
      ElMessage.error(errorMessageOf(e) || "撤销失败，请重试");
    } finally {
      settleUndoingLogId.value = null;
      await Promise.all([loadDanglingRefs(), loadSettleHistory()]);
    }
  }

  /** 加载域 G：缺账本孤儿流水（#2875）。
   *  与域 F 同构：只拉只读快照，写路径（回填 / 撤销）留在弹窗里；失败静默，
   *  单个扫描接口超时不该让工作台的其它域一起白屏。 */
  async function loadOrphanLedgers(): Promise<void> {
    orphanLoading.value = true;
    try {
      const res = await listOrphanLedgers();
      orphanLedgers.value = res.data ?? null;
      clearError("orphan");
    } catch {
      orphanLedgers.value = null;
      markError("orphan", "缺账本流水检查没能完成，检查网络后重试");
    } finally {
      orphanLoading.value = false;
    }
  }

  /** 加载 E账户对账中心数据（域 A） */
  async function loadEAccount(): Promise<void> {
    eLoading.value = true;
    try {
      const res = await getEaccountReconciliation();
      const data = (res as { data?: { items?: unknown[] } } | null)?.data ?? {};
      eItems.value = (data.items ?? []) as ReconciliationItem[];
      clearError("eaccount");
    } catch {
      eItems.value = [];
      markError("eaccount", "E账户对账数据没能加载，检查网络后重试");
    } finally {
      eLoading.value = false;
    }
  }

  /**
   * 域 A 归因 / 忽略：复用共用 composable，**不在本文件本地实现**。
   *
   * 此前这里手写了两个几乎相同的函数，且漏了 `ElMessageBox.confirm`——
   * 「归因覆盖」会删除渠道原记录（不可撤销），不确认等于单击即毁数据。
   * 收敛到 `useEaccountActions` 后与独立对账中心走同一条确认链路。
   * `loadEAccount` 是函数声明（提升），此处引用安全。
   */
  const { actingRecordId, actingAction, runAttribution } =
    useEaccountActions(loadEAccount);

  /** 传给域 A 面板的「哪个按钮在转圈」快照 */
  const eActing = computed<Acting>(() => ({
    recordId: actingRecordId.value,
    action: actingAction.value
  }));

  function handleEAccountCover(row: ReconciliationItem): void {
    if (guardWrite()) return;
    void runAttribution(row, "cover");
  }

  function handleEAccountIgnore(row: ReconciliationItem): void {
    if (guardWrite()) return;
    void runAttribution(row, "ignore");
  }

  /** 运行对账（域 B） */
  async function handleRun(): Promise<void> {
    // 快照态闸门：数据可能是几小时前的，写下去无法撤销（见 guardWrite 注释）
    if (guardWrite()) return;
    running.value = true;
    try {
      await runReconciliation("B");
      ElMessage.success("对账完成");
      // 域 B 是「算差异」，域 E 是「看有没有漏记税」——两件事但同一入口，
      // 一起刷新才符合用户对「运行对账」的预期（跑完看到的都是最新）。
      await Promise.all([loadDiscrepancies(), loadDividendTax()]);
    } catch (e) {
      ElMessage.error(errorMessageOf(e) || "对账失败");
    } finally {
      running.value = false;
    }
  }

  /**
   * 忽略一条差异：`permanent=false` 是忽略本期（下期对账会自己回来），
   * `true` 是「以后都不提醒我」（后端 `is_permanent` 逃生舱，下期 run 不覆盖）。
   *
   * #3872：提示里给「撤销」——同一工作台里「忽略重复组」早有撤销入口，普通差异却
   * 只能等下次对账自动恢复，误点一下就没法就地挽回。后端 `DELETE .../ignore/` 是
   * 忽略的逆操作（回到忽略前状态），这里复用 #3870 的轻量 toast 撤销模式。
   * #3932：两种语义的后果差一个量级，提示文案必须分开（永久不能只说「已忽略」）。
   */
  async function handleIgnore(
    row: DiscrepancyItem,
    permanent = false
  ): Promise<void> {
    // 快照态闸门：数据可能是几小时前的，写下去无法撤销（见 guardWrite 注释）
    if (guardWrite()) return;
    try {
      await ignoreDiscrepancy(row.id, { permanent });
      ElMessage({
        type: "success",
        duration: 5000,
        message: h("span", { class: "ignored-toast" }, [
          ignoredToastText(permanent),
          h(
            ElButton,
            {
              link: true,
              size: "small",
              type: "primary",
              onClick: () => void undoIgnore(row)
            },
            () => "撤销"
          )
        ])
      });
      await loadDiscrepancies();
    } catch (e) {
      ElMessage.error(errorMessageOf(e) || "忽略失败");
    }
  }

  /** 撤销忽略：把差异放回待办队列（#3872，以服务端返回的 restored 为准） */
  async function undoIgnore(row: DiscrepancyItem): Promise<void> {
    if (guardWrite()) return;
    try {
      const res = await undoIgnoreDiscrepancy(row.id);
      ElMessage.success(
        res.data?.restored
          ? "已撤销忽略，差异回到待办"
          : "这条差异已不在忽略状态"
      );
      await loadDiscrepancies();
    } catch (e) {
      ElMessage.error(errorMessageOf(e) || "撤销失败");
    }
  }

  /**
   * 「按流水重算份额」（#3134）：`quantity` 差异里唯一能真正改变差额的动作之一。
   *
   * 补录（increment）同时写流水与持仓，差额两端同步移动 ⇒ 恒等于补录前的值，所以
   * 这条差异原先在工作台上是**死路**。这里改写持仓这一侧，差额才会动。
   *
   * 只用于「流水算出来仍是正份额」的差异（判据在 `utils/discAction.ts`）：二次确认
   * 报出两个数——账上现在多少、流水算出来多少。流水算到 0 / 负数的差异走
   * 「改成账单份额」，后端也会拒绝用它清仓（`assert_recompute_keeps_position`）。
   */
  async function handleRecompute(row: DiscrepancyItem): Promise<void> {
    // 快照态闸门：数据可能是几小时前的，写下去无法撤销（见 guardWrite 注释）
    if (guardWrite()) return;
    try {
      await ElMessageBox.confirm(
        `将按这条持仓名下的流水重算份额：账上现在是 ${reconQuantity(
          row.actual_value
        )}，流水算出来是 ${reconQuantity(
          row.expected_value
        )}。重算后账上会改成流水的结果——如果这只的流水没记全，改完反而更不对；` +
          "确认流水是齐的再点。",
        "按流水重算份额",
        {
          type: "warning",
          customClass: "recon-dialog",
          confirmButtonText: "重算",
          cancelButtonText: "取消"
        }
      );
    } catch {
      return; // 用户取消
    }
    try {
      const res = await applyAdjustment(buildRecomputePayload(row));
      ElMessage.success(recomputeResultMessage(res.data));
      await loadDiscrepancies();
    } catch (e) {
      ElMessage.error(errorMessageOf(e) || "重算失败");
    }
  }

  /** 加载域 D：未忽略组 + 已忽略清单（一个接口拿不到两者，两次调用并发） */
  async function loadGhostDuplicates(): Promise<void> {
    ghostLoading.value = true;
    try {
      const [groupsRes, ignoredRes] = await Promise.all([
        listGhostDuplicates(),
        listGhostDuplicateIgnores()
      ]);
      ghostGroups.value = groupsRes.data?.groups ?? [];
      ghostIgnored.value = ignoredRes.data ?? [];
      clearError("ghost");
    } catch {
      ghostGroups.value = [];
      ghostIgnored.value = [];
      markError("ghost", "重复交易检查没能完成，检查网络后重试");
    } finally {
      ghostLoading.value = false;
    }
  }

  /** 忽略一组跨账本重复（幂等）；成功后重拉，未忽略组与已忽略清单同步变化 */
  async function handleGhostIgnore(
    group: GhostDuplicateGroupItem
  ): Promise<void> {
    // 快照态闸门：数据可能是几小时前的，写下去无法撤销（见 guardWrite 注释）
    if (guardWrite()) return;
    try {
      await ignoreGhostDuplicate(group.fingerprint);
      ElMessage.success("已忽略该组，可在下方撤销");
      await loadGhostDuplicates();
    } catch (e) {
      ElMessage.error(errorMessageOf(e) || "忽略失败");
    }
  }

  /** 撤销忽略（带乐观提示，以服务端返回的 deleted 为准） */
  async function handleGhostUndoIgnore(
    item: GhostDuplicateIgnore
  ): Promise<void> {
    // 快照态闸门：数据可能是几小时前的，写下去无法撤销（见 guardWrite 注释）
    if (guardWrite()) return;
    ghostUndoingId.value = item.id;
    try {
      const res = await undoGhostDuplicateIgnoreById(item.id);
      ElMessage.success(res.data?.deleted ? "已撤销忽略" : "该记录已不存在");
      await loadGhostDuplicates();
    } catch (e) {
      ElMessage.error(errorMessageOf(e) || "撤销失败");
    } finally {
      ghostUndoingId.value = null;
    }
  }

  /**
   * 删除组内某一笔流水（「留一份、删一份」的主路径）。
   *
   * 这里给二次确认：删除 `transactions` 会**连带重算持仓**（`DELETE /api/transactions/<id>/`
   * 后端行为），是不可逆操作，且域 D 的每一条都是用户自己录进来的真实数据。
   * 文案刻意不说「保留真实的那一份」——后端 `transactions.source` 为 NULL 时
   * 无法指出哪一份权威，这种断言是后端支撑不了的（见 issue 讨论）。
   */
  async function handleGhostDeleteTxn(txn: GhostDuplicateTxn): Promise<void> {
    // 快照态闸门：数据可能是几小时前的，写下去无法撤销（见 guardWrite 注释）
    if (guardWrite()) return;
    try {
      await ElMessageBox.confirm(
        `确认删除「${txn.ledger_name}」中的这一笔？${ACTION_RISK_HINTS.ghostDelete}`,
        "删除重复交易",
        {
          type: "warning",
          customClass: "recon-dialog",
          confirmButtonText: "删除",
          cancelButtonText: "取消"
        }
      );
    } catch {
      return; // 用户取消
    }
    ghostDeletingId.value = txn.id;
    try {
      await deleteTransaction(txn.id);
      ElMessage.success("已删除，持仓已重算");
      // 删除后指纹里的账本集合可能变化，整组重新扫描比本地摘一条更可靠
      await loadGhostDuplicates();
      await loadDiscrepancies();
    } catch (e) {
      ElMessage.error(errorMessageOf(e) || "删除失败");
    } finally {
      ghostDeletingId.value = null;
    }
  }

  return {
    loading,
    refreshing,
    writesBlocked,
    snapshotNotice,
    guardWrite,
    running,
    loadErrors,
    reload,
    loadAll,
    discs,
    bDiscs,
    cDiscs,
    eItems,
    eLoading,
    eActing,
    pendingDraftCount,
    totalPending,
    hasPending,
    dataDateLabel,
    domainPending,
    domainIgnored,
    ghostGroups,
    ghostIgnored,
    ghostLoading,
    ghostDeletingId,
    ghostUndoingId,
    taxItems,
    taxTotalCents,
    taxPendingCount,
    taxDeferredCount,
    taxExemptCount,
    taxLoading,
    danglingRefs,
    danglingLoading,
    loadDanglingRefs,
    settleHistory,
    settleUndoingLogId,
    loadSettleHistory,
    undoSettleClearedHistory,
    shareItems,
    shareLoading,
    loadShareIntegrity,
    clearShareByBill,
    dividendEvidenceItems,
    dividendEvidenceLoading,
    dividendRecomputeLogs,
    dividendBusyIds,
    loadDividendEvidence,
    recomputeDividend,
    undoDividendRecompute,
    orphanLedgers,
    orphanLoading,
    loadOrphanLedgers,
    loadDividendTax,
    loadDiscrepancies,
    loadEAccount,
    loadGhostDuplicates,
    handleGhostIgnore,
    handleGhostUndoIgnore,
    handleGhostDeleteTxn,
    loadPendingDraft,
    handleRun,
    handleIgnore,
    handleRecompute,
    handleEAccountCover,
    handleEAccountIgnore
  };
}
