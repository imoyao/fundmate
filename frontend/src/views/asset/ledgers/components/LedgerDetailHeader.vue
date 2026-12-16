<!--
  LedgerDetailHeader · 账户详情页页头（2026-12-07 结构重构）

  ## 为什么从 detail.vue / LedgerDetailOverview 里搬出来

  原来「返回 / 编辑 / 更多」是 detail.vue 顶部一条自制工具栏，而账户名 h2 却长在
  `LedgerDetailOverview` 里面——于是页内导航（`PageNav`）在 DOM 上排在标题**之前**，
  < xl 档实测：导航胶囊 top=208 / 236，账户名 top=264 / 292，读者第一眼看到的是
  「账本概览｜类现金｜收益日历…」，第二眼才是这本账叫什麼。

  页头与导航的顺序是**页面级**结构，不该由某个内容区块决定。故收敛成本组件：
  返回 → 页头（标题 / 副标题 / 操作）→ 其后才是 PageNav 与正文。

  ## 为什么用 PageHeaderBar 而不是自制 h2

  `frontend/design.md`「一层页头」：页面主标题走统一页头组件（组合详情页已迁）。
  账户页此前是 24px 的 h2，与全站 32px（--text-display）的 h1 不一致，同一层级的
  两个详情页标题一大一小。

  ⚠️ `PageHeaderBar` 自带 `padding: 0 24px`，而本页外壳 `.account-detail` 已有
  `p-4 md:p-6`——直接嵌套会**双边距**，标题相对下方卡片右移 24px（组合详情页实测
  282 vs 258，就是这样错开的）。本页由外壳承担内边距，故这里显式把组件内边距归零，
  两边左边缘对齐用真机实测钉住（390 / 1024 / 1440 三档都验）。
-->
<template>
  <div class="ledger-detail-header">
    <!-- 返回单独一行：与组合详情页同一手法。有历史就 back（保留「从哪来回哪去」），
         没有就回账户列表——直接输 URL / 刷新进来时 `router.back()` 是静默 no-op
         （#1845 回归修复，判据是 `history.state?.back`）。 -->
    <div class="ledger-detail-header__back">
      <el-button text data-action="back" @click="goBack">
        <IconifyIconOffline icon="ep:arrow-left" class="mr-1" /> 返回
      </el-button>
    </div>

    <PageHeaderBar :title="p.accountName" :subtitle="subtitle">
      <template #action>
        <!-- 只留两个入口（2026-11-15 收敛）：编辑高频、必须一找就有；更多收纳
             对账 / 批量迁移 / 归档 / 删除这些低频或破坏性动作。
             每个入口带 `data-action`：读屏、e2e 与 Agent 按语义定位，不靠文案猜。 -->
        <div v-if="p.accountInfo" class="ledger-detail-header__actions">
          <!-- #IA 2026-12-16：时间序列分析（日历 / 归因 / 结构 / 清仓）归投资复盘。
               这里给的是**带账户档的深链**：点开即本账户口径，不再让用户去复盘页下拉选一次。 -->
          <el-button
            v-if="p.ledgerId"
            data-action="view-analysis"
            @click="goAnalysis"
          >
            <IconifyIconOffline icon="ep:data-analysis" class="mr-1" />
            到投资复盘看完整分析
          </el-button>
          <el-button data-action="edit-account" @click="p.openEditDialog">
            <IconifyIconOffline icon="ep:edit" class="mr-1" /> 编辑
          </el-button>
          <el-dropdown trigger="click" @command="onCommand">
            <el-button data-action="more-actions" aria-label="更多账户操作">
              更多
              <IconifyIconOffline icon="ep:arrow-down" class="ml-1" />
            </el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="reconcile" data-action="reconcile">
                  对账
                </el-dropdown-item>
                <el-dropdown-item
                  command="migrate"
                  data-action="batch-migrate"
                  :disabled="p.holdingsTotal <= 0"
                >
                  批量迁移
                </el-dropdown-item>
                <el-dropdown-item
                  command="archive"
                  divided
                  data-action="archive"
                >
                  {{
                    p.accountInfo.is_active === false ? "激活账户" : "归档账户"
                  }}
                </el-dropdown-item>
                <el-dropdown-item command="delete" divided data-action="delete">
                  <span class="ledger-detail-header__danger">删除账户</span>
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </template>
    </PageHeaderBar>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive } from "vue";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import type { useLedgerDetailPage } from "../composables/useLedgerDetailPage";

defineOptions({ name: "LedgerDetailHeader" });

const props = defineProps<{ page: ReturnType<typeof useLedgerDetailPage> }>();
const p = reactive(props.page);

/**
 * 副标题 = 账户类型 + 组合归属。
 *
 * 原来这两项是「类型胶囊 + · 组合: X」，胶囊读起来像状态标签，而账户类型是
 * 稳定的元信息；页头的副标题槽位正是放它的地方（组合详情页同款，副标题写投资目的）。
 */
const subtitle = computed(() => {
  const base = p.subTitle || "";
  const portfolio = p.summaryData?.portfolio_name;
  return portfolio ? `${base} · 组合：${portfolio}` : base;
});

function goBack() {
  if (window.history.state?.back) {
    p.router.back();
    return;
  }
  p.router.push({ name: "AssetLedgers" });
}

/** 深链到复盘页的「单账户」档：scope / scope_id 是 useAnalysisScope 的 queryKeys。 */
function goAnalysis() {
  p.router.push({
    path: "/analysis",
    query: { scope: "ledger", scope_id: String(p.ledgerId) }
  });
}

/**
 * 「更多」菜单命令分发。
 *
 * 收进菜单的都是低频 / 破坏性动作，故不做二次确认以外的额外拦截：
 * 删除自己走 `DeleteLedgerDialog`（有持仓时要求二次确认），归档是幂等开关。
 * 判据只有一条：命令名与 `data-action` 一一对应，新增菜单项必须同时加分支，
 * 否则点了没反应（默认分支显式抛错，避免静默无声）。
 */
function onCommand(command: string) {
  switch (command) {
    case "reconcile":
      p.router.push({ name: "InvestmentReconcile" });
      return;
    case "migrate":
      p.migrationPanelRef?.openBatchMigrateDialog();
      return;
    case "archive":
      if (p.accountInfo) p.toggleArchiveDetail(p.accountInfo);
      return;
    case "delete":
      if (p.accountInfo) p.openDeleteDialog(p.accountInfo);
      return;
    default:
      throw new Error(`未知的账户操作：${command}`);
  }
}
</script>

<style scoped>
/* 外壳 `.account-detail` 已提供内边距（p-4 md:p-6），PageHeaderBar 自带的
   24px 横向内边距在这里是重复的 —— 归零后标题与下方卡片左边缘对齐。
   理由见文件头注释（组合详情页 282 vs 258 的实测反例）。 */
.ledger-detail-header :deep(.page-header) {
  padding-right: 0;
  padding-left: 0;
}

.ledger-detail-header__back {
  margin-bottom: var(--space-2);
}

.ledger-detail-header__actions {
  display: flex;
  gap: var(--space-1);
  align-items: center;
}

.ledger-detail-header__danger {
  color: var(--color-danger);
}
</style>
