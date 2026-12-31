<!--
  Watchlist · 自选页（完整管理）

  与探市页（/explore）的区别与关联：
  - 探市 = 引流沙盒（未登录用 localStorage 本地草稿，仅"看 + 轻收藏"，登录后隐藏添加并引导去自选页）；
    自选 = 权威管理（后端 watchlist API，分组/标签/批量/OCR/实时估值齐全）。
  - 两者表格刻意不共用：产品边界不同（观察 vs 管理）。共享的是底层 composable：
    useAssetSearch / useRealtimeQuotes / useAuthState（见 explore-watchlist-replan-2026-08-08 决策）。
  - 迁移桥：POST /api/watchlist/import/explore 将探市本地草稿导入自选。

  #980 P0-b 拆分（2026-09-24，纯结构拆分、零视觉/行为变更）：
  - 状态域：useWatchlist{Groups,Tags,Data,Toolbar,ColumnVisibility}（已有）+
    本目录 composables/ 的 useWatchlistValuation（估值）/ useWatchlistStickyLayout
    （吸顶与列拖拽）/ useWatchlistPageActions（缺口补齐、组内/多分组、速览、弹窗回调）。
  - 展示层：components/ 的 WatchlistHeadPrimary（头部第一行）、WatchlistFilterBar
    （筛选行，其内部再拆 FilterGroupTabs/FilterPanelPopover/FilterPanelBody）、
    WatchlistTableSection（表格区）、WatchlistTableFooter（底栏）、WatchlistDialogs（弹窗集合）。
  - 本文件只保留：composable 装配、renderCtx 注入、排序/hover 分发与生命周期编排。
-->
<template>
  <div
    ref="pageRef"
    class="watchlist-page"
    :style="{ backgroundColor: 'var(--bg-page)' }"
  >
    <!-- 单滚动容器语义（2026-09-05 根因修复）：本页不自造滚动容器，页面滚动
         全由布局层 .el-scrollbar__wrap 承担；.watchlist-scroll 只是无 overflow
         的普通包裹层（类名保留便于定位/测试），保证 CSS sticky 链不被截断。 -->
    <div class="watchlist-scroll">
      <!-- 主区域：单个工作区卡片，双行分区头部（#1281 第四轮）——
           第一行 head-primary 不吸顶（搜索框下滚自动隐藏），第二行
           WatchlistFilterBar 的 .filter-bar 与表格表头经 position:sticky 连续吸顶。 -->
      <CardBlock class="watchlist-card">
        <!-- 顶部大盘指数条（#watchlist banner）：常驻市场上下文，与下方「我的持仓」汇总条分层 -->
        <IndexMarketBar />
        <!-- 市场速览锚点条（2026-12-16 场景融合）：一点直达探市 detail / etf / emotion -->
        <WatchlistMarketBridge />
        <WatchlistFundFlowCard :sectors="fundFlow.sectorFlow.value" />

        <WatchlistHeadPrimary
          ref="headPrimary"
          :toolbar="toolbar"
          :data="data"
          :groups="groups"
          :toggle-btn-text="toggleBtnText"
          @toggle-realtime="realtime.toggle"
          @open-checkup="router.push('/asset/fund-checkup')"
          @open-alert-center="router.push('/asset/alert-center')"
          @open-quick-entry="emitter.emit('open-quick-entry')"
          @sync-applied="actions.onCatalogChanged"
        />

        <WatchlistFilterBar
          :groups="groups"
          :tags="tags"
          :toolbar="toolbar"
          :on-refresh="actions.onCatalogChanged"
          @view-change="data.handleViewChange"
          @filter-apply="data.handleViewChange"
          @clear-filters="data.clearAllFilters"
          @manage-groups="groupManagerVisible = true"
          @manage-group-items="actions.onManageGroupItems"
        />

        <!-- 持仓未入自选提示（#1458 后续：持仓即自选）：内联前 3 条明细 + 一键补齐，
             缺口多于 3 条时由「查看全部」打开 HoldingGapDialog（明细弹窗） -->
        <HoldingGapBanner
          v-if="holdingGaps.length > 0"
          :gaps="holdingGaps"
          :reconciling="reconciling"
          @add-all="handleAddAllToWatchlist"
          @view-all="actions.openGapDialog"
        />

        <!-- 合规横幅：仅在开启实时时出现（未开启实时时它没有意义） -->
        <RealtimeWarningBanner v-if="realtimeEnabled" />
        <!-- 状态 + 汇总数据条：**常驻**（不再 v-if realtimeEnabled）。
             未开实时时用静态价（最近交易日收盘价 / 确认净值）汇总兜底（#1245 /
             2026-09-22 用户反馈），数据与事件由 useWatchlistValuation 注入。
             2026-11-05 拆列后注入「今日估算 / 昨日盈亏」两份汇总，与表格两列同源；
             拿不到实时行情时今日估算为 null，汇总条该指标整块不渲染，不拿昨日数字顶替。 -->
        <WatchlistSummaryBar
          :realtime="realtime"
          :refreshing="refreshing"
          :fallback-summary="staticSummary"
          :today-estimate="todayEstimateSummary"
          :yesterday-pnl="yesterdayPnlSummary"
          @interval-change="onRefreshIntervalChange"
          @manual-refresh="handleManualRefresh"
        />
        <WatchlistTableSection
          :loading="loading"
          :items="items"
          :batch-mode="batchMode"
          :columns="dataColumns"
          :ctx="renderCtx"
          :is-empty-custom-group="isEmptyCustomGroup"
          :active-group-label="activeGroupLabel"
          :has-tag-filter="selectedFilterTagIds.length > 0"
          :sort-metrics="data.sortMetrics.value"
          @metric-change="onMetricChange"
          @import-from-platform="openPlatformImport"
          @sort-change="onSortChange"
          @selection-change="data.handleSelectionChange"
          @cell-mouse-enter="handleCellMouseEnter"
          @cell-mouse-leave="handleCellMouseLeave"
          @row-click="actions.onRowClick"
          @open-group-items="actions.openGroupItemsDialog"
          @table-ready="onTableReady"
        />

        <WatchlistTableFooter :data="data" />
      </CardBlock>

      <!-- 合规页脚：常驻页面底部，随页面滚动至最底部时自然显现（仅本页自绘，
         全局布局级页脚已通过路由 meta.hideFooter 隐藏，避免重复）。 -->
      <LayFooter />
    </div>

    <!-- 弹窗集合（添加/OCR/移除/标签/分组/组内/多分组/速览/设置，#980 拆分） -->
    <WatchlistDialogs
      :toolbar="toolbar"
      :data="data"
      :groups="groups"
      :tags="tags"
      :valuation="valuation"
      :actions="actions"
      :column-settings="columnSettings"
    />

    <!-- 表头列排序的键盘等价物（#1852）：操作提示与结果播报。
         role=status + aria-live=polite：只在文本变化时读一次，顺序变了但视觉上
         只是表头换位，不播报则屏幕阅读器用户完全感知不到。
         提示元素是表头 th 的 aria-describedby 目标，屏幕阅读器聚焦列头时会读它。 -->
    <span id="watchlist-col-hint" class="a11y-live">{{ COL_HINT }}</span>
    <p class="a11y-live" role="status" aria-live="polite">{{ announce }}</p>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import CardBlock from "@/components/CardBlock/index.vue";
import LayFooter from "@/layout/components/lay-footer/index.vue";
import RealtimeWarningBanner from "@/components/RealtimeWarningBanner/index.vue";
import WatchlistFilterBar from "@/views/asset/watchlist/WatchlistFilterBar.vue";
import WatchlistSummaryBar from "@/views/asset/watchlist/WatchlistSummaryBar.vue";
import WatchlistHeadPrimary from "@/views/asset/watchlist/components/WatchlistHeadPrimary.vue";
import IndexMarketBar from "@/views/asset/watchlist/components/IndexMarketBar.vue";
import WatchlistMarketBridge from "@/views/asset/watchlist/components/WatchlistMarketBridge.vue";
import WatchlistFundFlowCard from "@/views/asset/watchlist/components/WatchlistFundFlowCard.vue";
import WatchlistTableSection from "@/views/asset/watchlist/components/WatchlistTableSection.vue";
import WatchlistTableFooter from "@/views/asset/watchlist/components/WatchlistTableFooter.vue";
import WatchlistDialogs from "@/views/asset/watchlist/components/WatchlistDialogs.vue";
import HoldingGapBanner from "@/views/asset/watchlist/components/HoldingGapBanner.vue";
import { useWatchlistGroups } from "@/composables/useWatchlistGroups";
import { useWatchlistTags } from "@/composables/useWatchlistTags";
import { useWatchlistData } from "@/composables/useWatchlistData";
import { useWatchlistToolbar } from "@/composables/useWatchlistToolbar";
import { useWatchlistColumnVisibility } from "@/composables/useWatchlistColumnVisibility";
import { useWatchlistValuation } from "@/views/asset/watchlist/composables/useWatchlistValuation";
import { useWatchlistStickyLayout } from "@/views/asset/watchlist/composables/useWatchlistStickyLayout";
import { useWatchlistPageActions } from "@/views/asset/watchlist/composables/useWatchlistPageActions";
import { useWatchlistTable } from "@/views/asset/watchlist/composables/useWatchlistTable";
import { useWatchlistFundFlow } from "@/views/asset/watchlist/composables/useWatchlistFundFlow";
import { useWatchlistPageInit } from "@/views/asset/watchlist/composables/useWatchlistPageInit";
import type { SortMetric } from "@/views/asset/watchlist/sortMetric";
import { emitter } from "@/utils/mitt";

defineOptions({ name: "Watchlist" });

// 体检入口跳转（2026-12-17：从页内下拉卡迁到图标区 + 独立深度页）
const router = useRouter();

// 状态域装配（#980 拆分总纲）：分组 / 标签 / 数据 / 工具栏四类已有 composable
// + 估值 / 布局吸顶 / 页面动作三个新 composable，本文件只做编排。
const groups = useWatchlistGroups();
const tags = useWatchlistTags();
const toolbar = useWatchlistToolbar();
const data = useWatchlistData(groups, tags, toolbar);

// 资金面数据域（#watchlist 资金面卡 + 个股主力净流入 / 所属板块两列）：
// 绑定全量行，标的集合变化时拉取东财资金流并写回行对象。
const fundFlow = useWatchlistFundFlow();
fundFlow.bindAllItems(data.allItems);

// 当前品类（类型筛选命中单一品类时为其 asset_type；否则 null＝混合视图）。
// 供列显隐在「混合视图通用列 / 品类视图专属列」间切换（#1285）。
const activeCategory = computed<string | null>(() =>
  toolbar.selectedAssetTypes.value.length === 1
    ? toolbar.selectedAssetTypes.value[0]
    : null
);
// 列显隐偏好（#993）：localforage 本机持久化，SettingsDrawer 经 prop 共享同一实例
const columnSettings = useWatchlistColumnVisibility(activeCategory);

const valuation = useWatchlistValuation(data);
const actions = useWatchlistPageActions({ groups, tags, toolbar, data });

// 空态「从平台导入」：页面只做转发，弹窗宿主仍是操作区里那一份（避免两处入口两套状态）
const headPrimary = ref<InstanceType<typeof WatchlistHeadPrimary> | null>(null);
function openPlatformImport(provider: "qieman" | "ttfund") {
  headPrimary.value?.openImport(provider);
}

// #995 columnDefs 数据驱动 + #993 列显隐：visibleColumns 已按用户隐藏集过滤
//（仅 selection 因 type="selection" 无法 renderer 化，保留模板由 batchMode 注入；
//  原 marker 列已于 #1281 第四轮删除：置顶/关注状态改为产品列名称前内联渲染）──
const dataColumns = computed(() =>
  columnSettings.visibleColumns.value.filter(d => d.key !== "_selection")
);

const sticky = useWatchlistStickyLayout({
  data,
  toolbar,
  columnSettings,
  dataColumns,
  realtimeEnabled: valuation.realtimeEnabled
});
const { pageRef, onTableReady, announce, COL_HINT } = sticky;

// 表格渲染域（renderCtx 组装 / 行 hover / 排序分发），见 useWatchlistTable
const table = useWatchlistTable({
  groups,
  tags,
  toolbar,
  data,
  valuation,
  actions,
  activeCategory,
  columnSettings
});
const { renderCtx, onSortChange, handleCellMouseEnter, handleCellMouseLeave } =
  table;

/**
 * 复合列口径切换（今日估算 / 昨日盈亏 / 持仓市值 / 持仓收益）：只负责写回口径并持久化。
 *
 * 重排由表格区自己 emit `sort-change` 触发（见 WatchlistTableSection 的
 * `onMetricChange`）——这里不能再排一次，否则同一次点会发两轮请求。
 * 口径先落地是必须的：`sort-change` 紧接着读 `data.sortMetricOf(key)` 决定字段。
 */
function onMetricChange(payload: { key: string; metric: SortMetric }) {
  data.setSortMetric(payload.key, payload.metric);
}

const { activeGroupLabel } = groups;
const { selectedFilterTagIds } = tags;
const { items, loading } = data;
const { batchMode, groupManagerVisible } = toolbar;
const {
  realtime,
  realtimeEnabled,
  toggleBtnText,
  refreshing,
  staticSummary,
  todayEstimateSummary,
  yesterdayPnlSummary,
  handleManualRefresh,
  onRefreshIntervalChange
} = valuation;
const {
  holdingGaps,
  reconciling,
  handleAddAllToWatchlist,
  isEmptyCustomGroup
} = actions;

// ─────────────────────────────────────────────
// 生命周期：首屏取数顺序 + 持仓分组类型约束 + 分组切换刷新 + 吸顶/拖拽接线
// （#980 批 B2 拆入 composables/useWatchlistPageInit.ts，顺序即不变量，
//  改动前先读该文件里每一步的注释）
// ─────────────────────────────────────────────
useWatchlistPageInit({
  groups,
  tags,
  toolbar,
  data,
  actions,
  sticky,
  realtimeEnabled
});
</script>

<style scoped>
/* 视觉隐藏但保留给屏幕阅读器（#1852）。与 LedgerGroupsList 的 .a11y-live 同款——
   那套是 #1841 定的，这里直接沿用，不另立写法。 */
.a11y-live {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  white-space: nowrap;
  border: 0;
  clip: rect(0 0 0 0);
  clip-path: inset(50%);
}

/* 自选页容器：任何祖先/自身都不设 overflow:hidden/auto，否则会创建新的滚动
   容器、截断 .filter-bar / 表头的 sticky 上溯到布局滚动容器。
   min-width:0：列总宽超视口时防止 el-table 把整条 flex 链撑宽、产生页面级
   横向滚动条（#1341）；min-height 由脚本实测外层可视高度写入（空态时
   撑满一屏、footer 贴底）。 */
.watchlist-page {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}

/* 高密度列表页：取消全局 .main-content 的 48px 边距，避免上下白边吞掉表格行数。 */
.watchlist-page.main-content {
  padding: 0;
}

/* 无 overflow 的普通流包裹层（唯一滚动容器是布局 el-scrollbar__wrap）；
   flex column + flex-grow 吃满 .watchlist-page 的 min-height（footer 由此贴底）。 */
.watchlist-scroll {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}

/* 卡片 flex:1 撑满剩余高度：空态时卡片拉伸到一屏、表格区居中、footer 沉底；
   有数据时随内容增高（flex-grow 仅在有空余时作用，不压缩真实行）。 */
.watchlist-card {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  padding: var(--space-compact);
}

/* 合规页脚贴底：margin-top:auto 把空余空间让给上方卡片，footer 沉到可视区底部。 */
:deep(.app-footer) {
  margin-top: auto;
}

/* 估值条（实时开启时显示）：不吸顶，滚动时自然滚出视口；上限防内容溢出。 */
:deep(.summary-bar) {
  max-height: 48px;
  overflow: hidden;
}

/* 分组 Tab 行吸顶：相对外层布局滚动容器 sticky 贴顶（top:0），白遮罩从
   滚动容器顶开始覆盖（避免行从顶部穿透）；padding-top = --watchlist-sticky-gap
   （12px 呼吸感，脚本实测写入），表头吸顶偏移 = 其 offsetHeight 无缝衔接。
   祖先链（本页各层）不得有 overflow:hidden/auto，否则截断 sticky 上溯。 */
:deep(.filter-bar) {
  position: sticky;
  top: 0;
  z-index: 4;
  padding-top: var(--watchlist-sticky-gap, 12px);
  background: var(--bg-card);
}

/* ======================================
   输入框 / 下拉框的视觉已收敛到 element-plus.scss 的「输入基线（#1772）」：
   底色、边框、hover、focus、圆角由 --input-* 令牌统一驱动，本页不再
   自己写一套（原两条 :deep 块即因此删除 —— 它们设的 --el-input-focus-shadow
   EP 根本不读，一直是个死令牌）。需要局部差异时只在容器上覆盖令牌。
   ====================================== */

/* ======================================
   按钮物理反馈（去除缩放，仅保留符合规范的 translateY）
   ====================================== */
:deep(.el-button--primary:active) {
  box-shadow: none !important;
  transform: translateY(1px);
}

/* 规范要求：软按钮/其他按钮点击不进行缩放位移，仅背景加深 */
:deep(.el-button.is-text:active) {
  transform: none;
}
</style>
