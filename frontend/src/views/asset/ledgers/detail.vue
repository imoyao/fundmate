<!--
  账户详情页（/asset/ledgers/:id）· 页面壳

  2026-12-07 结构重构：区块顺序改由**本文件**决定，不再由某个内容组件决定。

  2026-12-16 IA 拆分：本页只回答「这个账户**现在**是什么、由什么构成、怎么改」——
  概览（含数据同步对照条）/ 类现金 / 资产明细 / 持仓明细 / 交易记录 / 编辑归档迁移。
  「这个账户**经历过**什么」（资金流动 / 收益日历 / 收益归因 / 持仓结构 / 穿透 /
  清仓复盘）统一归投资复盘；页头给的是带账户档的深链
  `/analysis?scope=ledger&scope_id=<id>`，**点开即以本账户口径呈现，无需再下拉选一次**。
  两个容器不再渲染同一批同源面板（navigation-ia.md §七「同一视口不许混两种数据作用域」）。

  页头（返回 / 标题 / 完整分析深链 / 编辑 / 更多）在这一层之上，`PageNav` 排在页头之后——
  `<xl` 档的导航胶囊不再排在账户名之前（实测修复前导航 top=208、标题 top=264）。
-->
<template>
  <div
    class="account-detail p-4 md:p-6 min-h-full"
    :style="{ backgroundColor: 'var(--bg-page)' }"
  >
    <!-- 页头：返回 / 账户名 + 类型与组合 / 编辑 / 更多。常驻渲染（不放进骨架屏分支）
         ——加载中也能返回，且骨架消失时不会产生一次标题位移。 -->
    <LedgerDetailHeader :page="page" />

    <!-- ✅ 核心修复：在外层增加一个 div，保证 <Transition> 动画时只有一个根节点 -->
    <div class="w-full">
      <!-- 加载状态：结构匹配的骨架屏。阈值控制（200ms）在 script 侧：请求太快则不显示，避免闪屏 -->
      <!-- 重复请求修复：内容块用 v-if="!loading" 而非骨架的 v-else。
           loading 只 true→false 翻一次，showSkeleton 的 200ms 阈值翻转只管骨架、
           不再卸载内容区——否则内容区会被「先挂载发请求→销毁→再挂载发请求」，
           真机实测 cash-flow / cleared-cycles / benchmark-excess 各请求两次。 -->
      <PageSkeleton
        v-if="loading && showSkeleton"
        :cards="3"
        :chart-cols="2"
        :table-rows="6"
      />

      <template v-if="!loading">
        <!-- 页内导航（#2739）：<xl 顶部锚点胶囊；xl+ 由正文右侧的目录 rail
             （PageToc）接管。两级互斥，条目由 usePageNav 按 DOM 里真实渲染的
             nav-* 锚点动态生成——整块不渲染的区块（如类现金为 0）自动不留死链。
             位置在页头之后：目录是正文的索引，不该排在页面标题之前。 -->
        <PageNav
          v-if="navItems.length > 1"
          :items="navItems"
          :active-id="navActiveId"
          @navigate="goToNavSection"
        />

        <div class="account-detail__body">
          <div ref="pageMain" class="account-detail__main">
            <!-- ① 账本概览：总资产 / 指标格 / 资产构成 + 数据同步对照条（同卡末尾） -->
            <LedgerDetailOverview :page="page" />

            <!-- ② Tab 切换 + 搜索同行（#982）：左 Tab 右搜索，共用一个输入框按当前 Tab 绑定。
                 property 账户（实物资产）不渲染持仓明细 / 交易记录两个 Tab——
                 实物只进 assets 表、不进 positions/transactions，两个 Tab 对它
                 是结构性的空面板（#3222 方案 1），整块收起。 -->
            <el-card v-if="!isProperty" class="mt-6" shadow="never">
              <div class="tabs-toolbar">
                <el-tabs
                  v-model="activeTab"
                  class="ledger-tabs"
                  @tab-change="onTabChange"
                >
                  <LedgerDetailHoldingsPane :page="page" />

                  <LedgerDetailTransactionsPane :page="page" />
                </el-tabs>
                <!-- 搜索框与 Tab 同行：按当前 Tab 绑定各自搜索词（#982） -->
                <SearchInput
                  v-model="activeSearch"
                  size="sm"
                  class="tab-search-input"
                  aria-label="搜索产品名称或代码"
                  placeholder="搜索产品名称 / 代码"
                  @input="onSearchInput"
                />
              </div>
            </el-card>
          </div>

          <!-- xl+ 右目录 rail：与顶部胶囊共用 items/activeId（usePageNav 下发） -->
          <PageToc
            v-if="navItems.length > 1"
            :items="navItems"
            :active-id="navActiveId"
            @navigate="goToNavSection"
          />
        </div>
      </template>

      <EditAccountDialog
        v-model:visible="showEditDialog"
        :ledger-id="ledgerId"
        :account-info="accountInfo"
        :ledgers="ledgers"
        :portfolio-list="portfolioList"
        :sales-institutions="salesInstitutions"
        :cash-ledgers="cashLedgers"
        @saved="onAccountUpdated"
      />

      <MigrateDialog
        ref="migrateDialogRef"
        :ledger-id="ledgerId"
        :same-type-ledgers="sameTypeLedgers"
        @migrated="loadHoldings"
      />

      <MigrationResolvePanel
        ref="migrationPanelRef"
        :ledgers="ledgers"
        :account-info="accountInfo"
        :sales-institutions="salesInstitutions"
        :ledger-id="ledgerId"
        :account-name="accountName"
        :same-type-ledgers="sameTypeLedgers"
        @committed="onMigrationCommitted"
      />

      <!-- 复用持仓明细抽屉同款的「编辑交易」弹窗，保证两处编辑字段一致（#982 体验统一） -->
      <TransactionEditDialog
        v-model="editTxnDialogVisible"
        :transaction="editingTxn"
        :asset-type="editingTxn?.asset_type"
        :symbol="editingTxn?.symbol"
        @saved="onTxnSaved"
      />

      <DeleteLedgerDialog
        v-model:visible="deleteDialogVisible"
        :ledger-id="deletingAccount?.id ?? 0"
        :ledger-name="deletingAccount?.name ?? ''"
        :position-count="holdingsTotal"
        @deleted="router.push({ name: 'AssetLedgers' })"
      />
    </div>
    <!-- 持仓明细抽屉 -->
    <PositionTransactionsDrawer
      v-model:visible="drawerVisible"
      :position-data="selectedPosition"
      :ledger-id="ledgerIdNum"
      @changed="refreshAfterPositionTxnChange"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from "vue";
import PageSkeleton from "@/components/PageSkeleton/index.vue";
import SearchInput from "@/components/SearchInput/index.vue";
import PageNav from "@/components/PageNav/index.vue";
import PageToc from "@/components/PageToc/index.vue";
import { usePageNav } from "@/composables/usePageNav";
import DeleteLedgerDialog from "./components/DeleteLedgerDialog.vue";
import PositionTransactionsDrawer from "./components/PositionTransactionsDrawer.vue";
import TransactionEditDialog from "./components/TransactionEditDialog.vue";
import EditAccountDialog from "./components/EditAccountDialog.vue";
import MigrateDialog from "./components/MigrateDialog.vue";
import MigrationResolvePanel from "./components/MigrationResolvePanel.vue";
import LedgerDetailHeader from "./components/LedgerDetailHeader.vue";
import LedgerDetailOverview from "./components/LedgerDetailOverview.vue";
import LedgerDetailHoldingsPane from "./components/LedgerDetailHoldingsPane.vue";
import LedgerDetailTransactionsPane from "./components/LedgerDetailTransactionsPane.vue";
import { useLedgerDetailPage } from "./composables/useLedgerDetailPage";
import { isPropertyLedger } from "@/composables/ledger/ledgerDetailSections";

defineOptions({ name: "LedgerDetail" });

// #980 P1-C 纯结构拆分：状态与动作收敛进 composables/useLedgerDetailPage.ts
// （组合既有三个领域 composable + 温柔提醒状态），子组件经 page prop 注入
// 同一实例。本文件只保留页面壳编排；解构后模板内自动解包 ref，绑定表达式与
// 拆分前逐字一致。
const page = useLedgerDetailPage();
const {
  router,
  accountInfo,
  holdingsTotal,
  migrationPanelRef,
  loading,
  showSkeleton,
  activeTab,
  onTabChange,
  activeSearch,
  onSearchInput,
  showEditDialog,
  ledgerId,
  ledgerIdNum,
  ledgers,
  portfolioList,
  salesInstitutions,
  cashLedgers,
  onAccountUpdated,
  sameTypeLedgers,
  loadHoldings,
  refreshAfterPositionTxnChange,
  accountName,
  onMigrationCommitted,
  editTxnDialogVisible,
  editingTxn,
  onTxnSaved,
  deleteDialogVisible,
  deletingAccount,
  drawerVisible,
  selectedPosition,
  migrateDialogRef,
  summaryData
} = page;

// 实物资产账户（property）：持仓明细 / 交易记录两个 Tab 对它是结构性空面板
// （#3222 方案 1「纯盘点」），整块收起。与概览区区块清单同源，见
// ledgerDetailSections.isPropertyLedger。
const isProperty = computed(() =>
  isPropertyLedger(summaryData.value?.ledger_type)
);

// ---------- 页内导航（#2739）----------
// 标签与各区块的 SectionHeader 标题**逐字一致**（读屏与视觉同一套词汇）。
// 2026-12-16 IA 拆分后本页只剩「现在是什么」三块：账本概览（含同步对照条）/
// 类现金 / 资产明细；分析类锚点已随区块一起移到复盘页，不留死链。
//
// 持仓明细 / 交易记录**不进目录**：它们是页面末端的 el-tabs（视图切换区），
// 一个锚点指不到两个 tab 中的哪一个，硬挂一个必然指错；它们也是页面最后一屏，
// 自然滚动即达。
const pageMain = ref<HTMLElement>();
const NAV_LABELS: Record<string, string> = {
  "nav-overview": "账本概览",
  "nav-cash-like": "类现金",
  "nav-asset-list": "资产明细"
};
const {
  items: navItems,
  activeId: navActiveId,
  goTo: goToNavSection
} = usePageNav(pageMain, {
  labels: NAV_LABELS,
  // 换账户 = 换页内容：作废上一次跳转意图并重扫锚点
  rescanOn: () => ledgerId.value
});
</script>

<style scoped>
/* 页内导航两级布局（components.md PageToc）：<xl 单列（胶囊在正文上方整条横跨）；
   xl+ 主列 + 160px 右目录 rail，列间距走 --space-5（与组合详情页同款宽度账）。 */
.account-detail__body {
  display: flex;
  gap: var(--space-5);
}

.account-detail__main {
  flex: 1;
  min-width: 0;
}

/* Tab 工具栏（#982）：搜索框绝对定位到 Tab 头右侧，与标签同一行。
   不能用 flex 横排——el-tabs 包含整个内容区，横排会把输入框挤到表格右侧。
   宽度由 SearchInput 的 size="sm" 档位承担，这里只保留定位职责。 */
.tabs-toolbar {
  position: relative;
}

.tab-search-input {
  position: absolute;
  top: 0;
  right: 0;
  z-index: 1;
}
</style>
