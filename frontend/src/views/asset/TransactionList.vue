<script setup lang="ts">
// 交易流水列表：状态与取数留在这一层，渲染与滚动细节交给三个子组件。
//
// 子组件分工：TransactionToolbar（卡头：视图切换 + 一级/二级筛选）、
// TransactionTableView（表格 + 分页 + 行展开详情按需取）、
// TransactionTimelineView（按月分组 + 触底加载）。纯展示口径集中在 transactionListModel.ts。
//
// 页面骨架按 docs/design/transaction-flow-redesign.md §二 的三条横带：
// 页头（我是谁）→ 汇总条（这段时间发生了什么）→ 列表卡（具体哪一笔）。
import { errorMessageOf } from "@/utils/errorMessage";
import ErrorState from "@/components/ErrorState/index.vue";
import { computed, onMounted, ref } from "vue";
import { usePageRefresh } from "@/composables/usePageRefresh";
import { Download } from "@element-plus/icons-vue";
import {
  getTransactionSummary,
  getTransactions,
  exportTransactions
} from "@/api/transactions";
import type { TransactionRecord, TransactionSummary } from "@/api/transactions";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import { ElMessage } from "element-plus";
import TransactionEditDialog from "./ledgers/components/TransactionEditDialog.vue";
import { reloadAfterDividendEdit } from "./ledgers/components/transactionEdit/transactionEditModel";
import ClearedCycleDrawer from "./cleared-cycles/ClearedCycleDrawer.vue";
import { useTxnCycle } from "./cleared-cycles/useTxnCycle";
import TransactionSummaryBar from "./transactionList/TransactionSummaryBar.vue";
import TransactionToolbar from "./transactionList/TransactionToolbar.vue";
import TransactionTableView from "./transactionList/TransactionTableView.vue";
import TransactionTimelineView from "./transactionList/TransactionTimelineView.vue";
import {
  buildFilterParams,
  buildTransactionParams,
  defaultFilters,
  summaryRangeLabel,
  type TransactionFilters
} from "./transactionList/transactionListModel";
import { useTransactionQuery } from "./transactionList/transactionQuery";

defineOptions({ name: "TransactionList" });

const viewMode = ref("table");
const transactions = ref<TransactionRecord[]>([]);
const loading = ref(false);
const loadingMore = ref(false);
const hasMore = ref(true);
const total = ref(0);
/** 列表加载失败（#3858）：切筛选失败时不得继续展示旧筛选数据，改走错误态 */
const listError = ref(false);
const currentPage = ref(1);
const pageSize = ref(10);
const filters = ref<TransactionFilters>(defaultFilters());

/** 表格视图的实例：编辑保存后要清它的展开详情缓存（否则展开行还显示改之前的备注） */
const tableViewRef = ref<InstanceType<typeof TransactionTableView> | null>(
  null
);

async function fetchData(isLoadMore = false) {
  if (loading.value || loadingMore.value) return;
  if (isLoadMore) loadingMore.value = true;
  else loading.value = true;

  try {
    const res = await getTransactions(
      buildTransactionParams(filters.value, currentPage.value, pageSize.value)
    );
    const newData = res?.data ?? [];
    transactions.value = isLoadMore
      ? [...transactions.value, ...newData]
      : newData;
    total.value = res?.total ?? 0;
    hasMore.value = transactions.value.length < total.value;
    listError.value = false;
  } catch (e) {
    // #3858：切筛选失败不能保留旧筛选的数据（会被读成「这段时间没有卖出记录」）；
    // 触底加载失败不动已有列表，仅首屏/切筛选失败清空并给错误态重试。
    listError.value = true;
    if (!isLoadMore) transactions.value = [];
    ElMessage.error(errorMessageOf(e) || "加载流水失败");
  } finally {
    loading.value = false;
    loadingMore.value = false;
  }
}

/**
 * 汇总条数据（设计 §四）。它只跟**筛选**走，不跟分页——翻页、触底加载都不该重取：
 * 汇总回答的是「这段时间怎么样」，与当前看到第几页无关。
 *
 * 失败**静默**：列表接口失败已经弹过 toast，汇总再弹一个就是两条噪声；而汇总未取到时
 * 汇总条整块不渲染，页面照常可用。
 */
const summary = ref<TransactionSummary | null>(null);
const summaryLoading = ref(false);
const summaryLabel = computed(() => summaryRangeLabel(filters.value));
/** 请求序号：快速连点筛选时，先发出的慢响应不许覆盖后发的结果（否则数字会对不上筛选） */
let summarySeq = 0;

async function fetchSummary() {
  const seq = ++summarySeq;
  summaryLoading.value = true;
  try {
    const res = await getTransactionSummary(buildFilterParams(filters.value));
    if (seq !== summarySeq) return;
    summary.value = res?.data ?? null;
  } catch {
    // 保持上一次的数字（若已有）；没有就继续不渲染。切筛选失败时不硬造 0。
    if (seq === summarySeq && !summary.value) summary.value = null;
  } finally {
    if (seq === summarySeq) summaryLoading.value = false;
  }
}

/**
 * 重取但保留页码（#3865）：外部导航恢复的页码来自 URL，不能再重置回 1。
 * 筛选变化 / 清空筛选仍走 resetAndFetch（下面）——那里页码本就该归 1。
 */
const reloadKeepPage = () => {
  hasMore.value = true;
  // #3858：先清空，避免切换筛选期间仍展示上一组筛选的旧数据
  transactions.value = [];
  fetchData();
  fetchSummary();
};

// 重置刷新（筛选变化 / 清空筛选 / 清 symbol 都走这里）
const resetAndFetch = () => {
  currentPage.value = 1;
  reloadKeepPage();
};

/**
 * 筛选项变化。原实现把 `fetchData` 直接挂在 `@change` 上，Element Plus 会把
 * 新值当第一个参数传进去，于是 `isLoadMore` 收到 `"buy"` 这种真值——变成
 * 追加模式（旧筛选的结果留在列表里）且页码不重置。这里显式忽略载荷走重置刷新。
 */
const onFilterChange = () => {
  resetAndFetch();
};

// 时间线触底加载下一页
const onLoadMore = () => {
  currentPage.value++;
  fetchData(true);
};

/**
 * 清除 symbol 预筛（#2160）。query 同步交给 useTransactionQuery 的 watch——
 * 只清本地状态的话，刷新页面 query 会把筛选原样带回来，用户清不掉。
 */
function clearSymbolFilter() {
  filters.value.symbol = "";
  resetAndFetch();
}

/** 重置全部筛选（工具栏「重置筛选」）：整对象换回默认值，query 同步同上 */
function clearAllFilters() {
  filters.value = defaultFilters();
  resetAndFetch();
}

// 行内编辑
/** 保存回写后用于就地刷新表格行的字段（来自编辑弹窗 saved 载荷） */
interface SavedTxn {
  id?: number;
  asset_type?: string;
  symbol?: string;
  quantity?: number | null;
  price?: number | null;
  amount?: number | null;
  fee?: number | null;
  trade_date?: string | null;
  confirm_date?: string | null;
  notes?: string | null;
  import_hash?: string | null;
  /** 非 null = 编辑的是分红行：可能新增 / 删除配对买入，必须重拉列表 */
  dividend_mode?: import("@/constants").DividendMode | null;
}

const editDialogVisible = ref(false);
const editingTxn = ref<SavedTxn | null>(null);
function openEdit(row: unknown) {
  editingTxn.value = row as SavedTxn;
  editDialogVisible.value = true;
}
function handleSaved(raw: unknown) {
  const data = raw as SavedTxn;
  if (reloadAfterDividendEdit(data, reloadKeepPage)) return;
  const idx = transactions.value.findIndex(t => t.id === data?.id);
  if (idx !== -1) {
    Object.assign(transactions.value[idx], {
      quantity: data.quantity,
      price: data.price,
      amount: data.amount,
      fee: data.fee,
      trade_date: data.trade_date,
      confirm_date: data.confirm_date,
      notes: data.notes,
      import_hash: data.import_hash
    });
  }
  // 展开详情是「取一次就缓存」的：不清掉的话，改完备注再展开那一行仍显示改前的内容。
  tableViewRef.value?.clearDetails();
  // 金额 / 手续费可能被改过，汇总要跟着变——否则改完一笔，上面那行数字还说旧话。
  fetchSummary();
}

/**
 * 「所属轮次」入口（卖出行）：流水页不重建一套清仓口径，只做**定位**——
 * 按这笔卖出的流水 id 找到它落在哪一轮，再交给三处共用的 `ClearedCycleDrawer`
 * 展示（与账户页 / 产品页 / 复盘页同一份抽屉、同一份后端口径）。
 *
 * 取数按 symbol 缓存并跨两个视图共享（表格 / 时间线），所以状态放在页面这一层：
 * 挂在某个视图里，切视图就丢缓存、抽屉也会随视图卸载。
 */
const { drawerVisible, selected, resolvingId, openByTxn } = useTxnCycle();

// 导出全部交易流水
const exporting = ref(false);

const handleExport = async () => {
  if (exporting.value) return;
  exporting.value = true;
  try {
    await exportTransactions();
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "导出失败");
  } finally {
    exporting.value = false;
  }
};

// 分页
const onPageChange = (page: number) => {
  currentPage.value = page;
  fetchData();
};
const onSizeChange = (size: number) => {
  pageSize.value = size;
  currentPage.value = 1;
  fetchData();
};

/** 任何页面记完账都要重拉列表与汇总：编辑交易只做本地 Object.assign 时，
 *  分页 / 排序 / 总数仍是旧快照，被 keepAlive 复用后更不会自己更新。 */
usePageRefresh(() => {
  void fetchData();
  fetchSummary();
});

/**
 * #3865：URL query 双向接线。本地状态（筛选/页码/视图）变化 → replace 写回 URL；
 * 外部导航（后退/前进/新 URL）→ 恢复状态并 reloadKeepPage 重取（页码来自 URL，不重置）。
 * 原 `?symbol=` 机制（#2160）一并纳入，语义不变。
 */
const { applyQuery } = useTransactionQuery(
  { filters, currentPage, pageSize, viewMode },
  reloadKeepPage
);

onMounted(() => {
  // 先按 query 定筛选再取数，否则会先用默认筛选拉一次全量再改
  applyQuery();
  fetchData();
  fetchSummary();
});
</script>

<template>
  <div
    class="transaction-list min-h-full"
    :style="{ background: 'var(--bg-page)' }"
  >
    <!-- 页头：一层就够。此前是 h2 + 副标题，下面再起一张筛选卡——同一屏两个头顶 -->
    <PageHeaderBar
      title="交易流水"
      subtitle="买入、卖出、转入转出的完整记录，按交易日倒序排列"
    >
      <template #action>
        <el-button :icon="Download" :loading="exporting" @click="handleExport">
          导出 CSV
        </el-button>
      </template>
    </PageHeaderBar>

    <div class="transaction-list__shell">
      <!-- 汇总条：跟随筛选，一行读完（设计 §二 第二带）。数据未就绪时自身不渲染，
           所以这里不需要再造一个「加载中」的壳。 -->
      <TransactionSummaryBar
        :summary="summary"
        :label="summaryLabel"
        :loading="summaryLoading"
      />

      <!-- 筛选卡头与列表同处一张卡（设计 §六）。body padding 归零：卡头自带内边距，
           再叠一层 EL 默认的 20px 会让「卡头贴边、列表缩进」两处对不齐。 -->
      <el-card shadow="never" :body-style="{ padding: '0' }">
        <TransactionToolbar
          v-model:view-mode="viewMode"
          v-model:filters="filters"
          :total-count="total"
          :loading="loading"
          @change="onFilterChange"
          @reset="resetAndFetch"
          @clear-symbol="clearSymbolFilter"
          @clear-filters="clearAllFilters"
        />

        <ErrorState
          v-if="listError"
          kind="error"
          message="该筛选下加载失败"
          hint="请检查网络后重试"
          @retry="resetAndFetch"
        />

        <TransactionTableView
          v-else-if="viewMode === 'table'"
          ref="tableViewRef"
          :transactions="transactions"
          :loading="loading"
          :total="total"
          :current-page="currentPage"
          :page-size="pageSize"
          :resolving-id="resolvingId"
          @page-change="onPageChange"
          @size-change="onSizeChange"
          @edit="openEdit"
          @cycle="openByTxn"
        />

        <TransactionTimelineView
          v-else-if="viewMode === 'timeline'"
          :transactions="transactions"
          :loading="loading"
          :loading-more="loadingMore"
          :has-more="hasMore"
          :resolving-id="resolvingId"
          @edit="openEdit"
          @cycle="openByTxn"
          @load-more="onLoadMore"
        />
      </el-card>
    </div>

    <!-- 行内编辑弹窗 -->
    <TransactionEditDialog
      v-model="editDialogVisible"
      :transaction="editingTxn"
      :asset-type="editingTxn?.asset_type"
      :symbol="editingTxn?.symbol"
      @saved="handleSaved"
    />

    <!-- 轮次明细抽屉（卖出行「所属轮次」的落点）：与账户页 / 产品页 / 复盘页同一个
         组件，这里不重画任何口径，只负责「这一笔落在哪一轮」的定位 -->
    <ClearedCycleDrawer v-model="drawerVisible" :cycle="selected" />
  </div>
</template>

<style scoped>
/* 与 PageHeaderBar 的 max-width / 横向内边距对齐（同 dividends 页的 shell 口径） */
.transaction-list__shell {
  max-width: var(--layout-content-width);
  padding: 0 var(--space-standard);
  margin: 0 auto;
}
</style>
