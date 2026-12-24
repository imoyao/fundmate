<template>
  <div class="recon-workbench-page">
    <WorkbenchHead
      :running="running"
      :updated-at="updatedAt"
      @run="handleRun"
    />

    <!-- 内容列与 PageHeaderBar 同宽同内边距，保证左边缘严格对齐（design.md 页头规范） -->
    <div class="recon-shell">
      <!-- 部分 loader 失败不能伪装成「没有待办」：明确报出来并给重试入口 -->
      <SoftBanner
        v-if="errorCount > 0"
        class="recon-load-error"
        variant="warning"
        icon="ep:warning"
      >
        有 {{ errorCount }} 类数据没能加载，待办队列可能不完整。
        <span v-if="snapshotNotice"> {{ snapshotNotice }}</span>
        <template #actions>
          <el-button size="small" @click="loadAll">重新加载</el-button>
        </template>
      </SoftBanner>

      <!-- ① 主行动引导：待确认 → 确认处理 CTA；否则引导去核对；全空给清空态 -->
      <ReconActionHero
        :ready-count="readyCount"
        :judge-count="judgeCount"
        :loading="firstLoadLoading"
        :disabled="writesBlocked"
        @batch="openBatchAll"
        @go-judge="setSegment('judge')"
        @go-import="goTo('/inventory/investment/import')"
      />

      <!-- 待入库草稿：只留一句跳转（2026-12-08 起对账中心不再原地确认入库） -->
      <ReconDraftSummary
        :count="pendingDraftCount"
        @go-import="goTo('/inventory/investment/import')"
      />

      <!-- 最近补建的已清仓持仓（#3962）：关闭结果弹窗后仍可找回操作编号、去账本查看或撤销 -->
      <DanglingRefSettleClearedHistory
        :items="settleHistory"
        :busy-log-id="settleUndoingLogId"
        @undo="undoSettleClearedHistory"
      />

      <!-- 分红记账证据缺口已并入待办队列（2026-12-21）：按 remedy.action 归到
           「补记缺漏 / 修正数据」，点开抽屉看流水、补流水、重算、撤销。 -->
      <!-- 份额被流水反证已并入待办队列（2026-12-22）：16 只 oversold_cleared 与域 B
           待处理差异零重叠，故直接作为队列项，不再占首屏一条折叠面板。 -->

      <!-- 转股候选（#3644）：确认后按账面价值结转，会改动金额与已实现，
            故成功后整页重拉。没有待确认/可撤销的转股时整段不渲染（不留空态占位）。 -->
      <BondConversionPanel
        v-if="bondHasItems"
        v-model:open="bond.open.value"
        v-model:ignored-open="bond.ignoredOpen.value"
        :candidates="bond.candidates.value"
        :ignored="bond.ignored.value"
        :load-error="bond.loadError.value"
        :applying-key="bond.applyingKey.value"
        :busy="bond.busy.value || writesBlocked"
        @toggle="bond.toggle"
        @load="bond.load"
        @confirm="bond.confirmApply"
        @not-conversion="bond.markNotConversion"
        @undo-ignore="bond.undoIgnore"
      />

      <!-- ② 状态分段 + ③ 列表 -->
      <section class="recon-queue">
        <SectionHeader
          :title="taskLabel ? `待办队列 · ${taskLabel}` : '待办队列'"
        />

        <ReconQueueFilter
          :segment="filter.segment"
          :options="segmentOptions"
          :keyword="filter.keyword"
          :batch-id="filter.batchId"
          :batch-options="batchOptions"
          :result-count="visibleItems.length"
          @update:segment="setSegment"
          @update:keyword="setKeyword"
          @update:batch-id="setBatch"
          @reset="resetFilter"
        />

        <!-- judge 段内类型 chips：把待核对再按三类财务动作细分 -->
        <ReconTaskChips
          v-if="filter.segment === 'judge'"
          :active="filter.task"
          :counts="chipCounts"
          @select="selectTask"
        />

        <ReconTaskBrief v-if="filter.task !== 'all'" :task="filter.task" />

        <ReconStatusState
          :loading="firstLoadLoading"
          :empty="visibleItems.length === 0"
          empty-title="这个筛选下没有待办"
          empty-hint="换一个分段或清除关键词，也可以点分段器查看已处理记录。"
        >
          <ul class="recon-queue__list">
            <ReconQueueCard
              v-for="item in pagedItems"
              :key="item.id"
              :item="item"
              :active="activeDetailId === item.id"
              @open="openItem"
            />
          </ul>
        </ReconStatusState>

        <ReconQueuePagination
          :page="page"
          :page-size="pageSize"
          :total="visibleItems.length"
          @update:page="setPage"
          @update:page-size="setPageSize"
          @changed="scrollQueueTop"
        />
      </section>

      <ReconQueueDetail
        :item="activeItem"
        :open="detailOpen"
        :domain="activeDomain"
        :ctx="detailContext"
        :active-stage="activeStage"
        @close="closeDetail"
        @refresh="reload"
        @supplement="openSupplement"
        @recompute="handleRecompute"
        @ignore="handleIgnore"
        @fix-dangling="openDanglingFix"
        @eaccount-cover="handleEAccountCover"
        @eaccount-ignore="handleEAccountIgnore"
        @ghost-ignore="handleGhostIgnore"
        @ghost-undo-ignore="handleGhostUndoIgnore"
        @ghost-delete-txn="handleGhostDeleteTxn"
        @dividend-action="onDividendAction"
        @go-to="goTo"
        @fix-orphan="openOrphanFix"
        @go-transactions="openTrailDrawer"
        @clear-share="clearShareByBill"
      />

      <!-- 份额/分红面板的「去核对」就地抽屉：看流水 + 补录/修改，不离开对账现场 -->
      <!-- recon-symbol-allow：symbol 只作流水查询条件，标题走 :product-name="trailTarget.productName"（后端产品名）。 -->
      <ReconTrailDrawer
        v-if="trailTarget"
        v-model:visible="trailVisible"
        :symbol="trailTarget.symbol"
        :ledger-id="trailTarget.ledgerId"
        :product-name="trailTarget.productName"
        :asset-type="trailTarget.assetType"
        @changed="onTrailChanged"
      />

      <SupplementDialog
        v-model="supplementVisible"
        :target="supplementTarget"
        @submitted="reload('discrepancies')"
      />
      <DanglingRefFixDialog
        v-model="danglingFixVisible"
        :group="danglingFixGroup"
        @submitted="reload('dangling')"
      />
      <ReconBatchDialog
        v-model="batchVisible"
        :items="batchItems"
        @submitted="onBatchSubmitted"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { usePageRefresh } from "@/composables/usePageRefresh";
import SoftBanner from "@/components/SoftBanner/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import WorkbenchHead from "./components/WorkbenchHead.vue";
import ReconActionHero from "./components/ReconActionHero.vue";
import ReconDraftSummary from "./components/ReconDraftSummary.vue";
import ReconTaskBrief from "./components/ReconTaskBrief.vue";
import ReconTaskChips from "./components/ReconTaskChips.vue";
import ReconQueueFilter from "./components/ReconQueueFilter.vue";
import ReconStatusState from "./components/ReconStatusState.vue";
import ReconQueueCard from "./components/ReconQueueCard.vue";
import ReconQueuePagination from "./components/ReconQueuePagination.vue";
import ReconQueueDetail from "./components/ReconQueueDetail.vue";
import ReconTrailDrawer from "./components/ReconTrailDrawer.vue";
import ReconBatchDialog from "./components/ReconBatchDialog.vue";
import SupplementDialog from "./components/SupplementDialog.vue";
import DanglingRefFixDialog from "./components/DanglingRefFixDialog.vue";
import DanglingRefSettleClearedHistory from "./components/DanglingRefSettleClearedHistory.vue";
import BondConversionPanel from "./components/BondConversionPanel.vue";
import { taskMeta } from "./constants/reconTasks";
import type { ReconQueueSource } from "./utils/reconQueue";
import type { DividendEvidenceItem } from "@/api/reconciliation";
import type { DividendActionKey } from "./utils/dividendAction";
import { useWorkbenchDomains } from "./composables/useWorkbenchDomains";
import { useReconQueue } from "./composables/useReconQueue";
import { useWorkbenchActions } from "./composables/useWorkbenchActions";
import { useBondConversion } from "./composables/useBondConversion";
import { useTrailDrawer } from "./composables/useTrailDrawer";

defineOptions({ name: "ReconcileWorkbench" });

/** 七个 loader 与写操作收口在 useWorkbenchDomains；队列状态收口在 useReconQueue；
 *  弹窗与寻址收口在 useWorkbenchActions。本文件只负责「摆组件 + 传值」。 */
const domains = useWorkbenchDomains();

const {
  running,
  discs,
  eItems,
  ghostGroups,
  ghostIgnored,
  taxItems,
  danglingRefs,
  settleHistory,
  settleUndoingLogId,
  undoSettleClearedHistory,
  orphanLedgers,
  shareItems,
  clearShareByBill,
  dividendEvidenceItems,
  dividendRecomputeLogs,
  recomputeDividend,
  undoDividendRecompute,
  pendingDraftCount,
  dataDateLabel,
  loadErrors,
  reload,
  loadAll,
  refreshing,
  writesBlocked,
  snapshotNotice,
  handleRun,
  handleIgnore,
  handleRecompute,
  handleEAccountCover,
  handleEAccountIgnore,
  handleGhostIgnore,
  handleGhostUndoIgnore,
  handleGhostDeleteTxn
} = domains;

/** 转股面板的状态与写操作提到页面级：空态不渲染面板，但仍要在加载后才知道有没有候选。 */
const bond = useBondConversion(() => void loadAll());
void bond.load();

/** 任何写操作（本页或其它页）之后全量重拉七个域：旧实现只刷命中的那一域，
 *  其余域的计数与队列仍是上一轮快照，用户会以为操作没生效。防抖 300ms 会自动合并。 */
usePageRefresh(() => {
  void loadAll();
  void bond.load();
});

/** 七个后端域的原始快照 → 一条用户待办队列（纯函数，见 utils/reconQueue.ts） */
const queueSource = computed<ReconQueueSource>(() => ({
  discrepancies: discs.value,
  eItems: eItems.value,
  ghostGroups: ghostGroups.value,
  ghostIgnored: ghostIgnored.value,
  taxItems: taxItems.value,
  dividendEvidence: dividendEvidenceItems.value,
  // 份额被流水反证（2026-12-22 由首屏折叠面板并入队列，见 reconQueue.shareIntegrityItem）
  shareIntegrity: shareItems.value,
  // 会话内 log id 注入纯函数构建，只用来标「可撤销」；写操作仍在 index 层执行
  dividendRecomputeLogIds: Object.keys(dividendRecomputeLogs.value).map(Number),
  dangling: danglingRefs.value,
  orphan: orphanLedgers.value
}));

/** 首屏加载态：数据未回时 ready=0 是假象，必须压住自动落档。
 *  算式收口在 domains（#3963）：新增 loader 只改一处，页面不再另拼一份。 */
const isLoading = refreshing;
/** 只有在「没有快照可先看」时才用整屏 loading；有快照时列表立刻可见（#3963） */
const firstLoadLoading = computed(
  () => isLoading.value && !writesBlocked.value
);

const queue = useReconQueue(queueSource, isLoading);
const {
  filter,
  visibleItems,
  page,
  pageSize,
  pagedItems,
  setPage,
  setPageSize,
  segmentOptions,
  chipCounts,
  readyCount,
  judgeCount,
  batchOptions,
  selectTask,
  setSegment,
  setKeyword,
  setBatch,
  resetFilter
} = queue;

const {
  detailContext,
  detailOpen,
  activeDetailId,
  activeDomain,
  activeItem,
  activeStage,
  supplementVisible,
  supplementTarget,
  danglingFixVisible,
  danglingFixGroup,
  batchVisible,
  openSupplement,
  openDanglingFix,
  goTo,
  openItem,
  closeDetail,
  scrollQueueTop,
  openBatchAll,
  onBatchSubmitted,
  openOrphanFix,
  batchItems
} = useWorkbenchActions(domains, queue);

/** 「去核对」就地抽屉：状态与刷新判据收口在 composable（评审稿 §3.2） */
const { trailTarget, trailVisible, openTrailDrawer, onTrailChanged } =
  useTrailDrawer(reload, domains.guardWrite);

/** 分红待办的三个动作：判据在 dividendAction.ts，这里只把 key 分发到页面已有函数 */
function onDividendAction(
  key: DividendActionKey,
  row: DividendEvidenceItem
): void {
  if (key === "goTrail") openTrailDrawer(row);
  else if (key === "recompute") void recomputeDividend(row);
  else void undoDividendRecompute(row);
}

const taskLabel = computed(() => {
  const task = filter.value.task;
  return task === "all" ? null : taskMeta(task).label;
});
const errorCount = computed(() => Object.keys(loadErrors.value).length);
/** 转股面板只有在有候选或未确认忽略项时才出现；空态不渲染，避免用「没有待确认」占用视线。 */
const bondHasItems = computed(
  () =>
    bond.candidates.value.length > 0 ||
    bond.ignored.value.length > 0 ||
    bond.loadError.value.length > 0
);
const updatedAt = computed(() =>
  dataDateLabel.value === "—" ? "" : `${dataDateLabel.value} 数据`
);
</script>

<style scoped>
.recon-workbench-page {
  font-family: var(--font-ui);
  font-variant-numeric: tabular-nums;
}

.recon-shell {
  display: flex;
  flex-direction: column;
  max-width: var(--layout-content-width);
  padding: 0 var(--space-standard);
  margin: 0 auto;
}

.recon-queue {
  margin-top: var(--space-standard);
}

.recon-queue__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: 0;
  margin: 0;
}
</style>

<style lang="scss" src="./styles/reconButtons.scss"></style>
