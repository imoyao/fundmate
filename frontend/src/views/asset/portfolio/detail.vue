<template>
  <div class="portfolio-detail p-4 md:p-6 min-h-full">
    <div class="mb-4">
      <el-button text @click="router.push('/asset/portfolios')">
        <IconifyIconOffline icon="ep:arrow-left" class="mr-1" /> 返回组合列表
      </el-button>
    </div>

    <PageSkeleton v-if="loading" :cards="3" :chart-cols="1" :table-rows="4" />

    <template v-else-if="portfolio">
      <!-- 页头统一走 PageHeaderBar（2026-10-25 前手写 h2，与 --text-display 不一致） -->
      <PageHeaderBar
        :title="portfolio.name"
        :subtitle="portfolio.purpose || '未设定投资目的'"
      >
        <template #action>
          <el-button @click="editVisible = true">编辑</el-button>
          <el-popconfirm
            title="确定删除此组合？关联账户将自动解绑。"
            confirm-button-text="删除"
            cancel-button-text="取消"
            @confirm="handleDelete"
          >
            <template #reference>
              <el-button type="danger" text>删除</el-button>
            </template>
          </el-popconfirm>
        </template>
      </PageHeaderBar>

      <!-- 页内导航：<xl 顶部胶囊；xl+ 右侧 PageToc rail。条目由 usePageNav 扫真实 nav-* 锚点生成。 -->
      <PageNav
        v-if="navItems.length > 1"
        :items="navItems"
        :active-id="navActiveId"
        @navigate="goToNavSection"
      />

      <div class="portfolio-detail__body">
        <div ref="pageMain" class="portfolio-detail__main">
          <!-- 基础信息指标卡（hero 概览，不进目录） -->
          <MetricGrid class="mb-6">
            <MetricCard
              title="关联账户"
              :value="linkedLedgers.length"
              unit="个"
            />
            <MetricCard
              title="目标收益率"
              :value="portfolio.target_return ?? null"
              unit="%"
            />
            <MetricCard
              title="基准指数"
              :value="benchmarkLabel"
              :caption="benchmarkCaption"
            />
            <!-- #2134：区间超额（区间由本页 `range` 持有，与下方曲线同档）；缺数据由 MetricCard 显示「--」，不造 0 -->
            <MetricCard
              title="超额收益"
              :value="excessValue"
              unit="%"
              :caption="excessCaption"
              :value-color="excessColor"
            />
          </MetricGrid>

          <!-- 超额走势（#2685/#3107/#3112）：周期与数据都由本页持有，曲线只负责画 -->
          <PortfolioExcessTrend
            v-model:range="range"
            :state="excessState"
            class="mb-6"
            :portfolio-id="portfolioId"
            @updated="fetchExcess"
          />

          <!-- 组合收益（#871 三口径卡，#980 拆出） -->
          <PortfolioReturnCard id="nav-return" :portfolio-id="portfolioId" />

          <!-- 货币基金收益（组合维度：按 ledger_id 聚合关联账户；与 XIRR 并列，不与 XIRR 相加） -->
          <PortfolioMoneyFundCard
            id="nav-money-fund"
            :portfolio-id="portfolioId"
          />

          <!-- 资金流动（#2681）：与上面的收益率并列看，才分得清「赚得多」还是「投得多」 -->
          <div class="mb-6">
            <CashFlowPanel id="nav-cash-flow" :portfolio-id="portfolioId" />
          </div>

          <!-- #2135 收益归因（动线：表现 → 归因 → 结构 → 明细，与产品详情页一致）。
               根节点是 template 分片，fallthrough 落不上 id，故包一层。 -->
          <div id="nav-attribution">
            <PnlAttribution :portfolio-id="portfolioId" />
          </div>

          <!-- 配置目标：组合是问责单元，问责要有一条自己定过的线（理由见组件文件头）。 -->
          <PortfolioAllocationSection
            id="nav-allocation"
            :portfolio-id="portfolioId"
            class="mb-6"
          />

          <!-- 持仓结构（#2617）：大类占比 → 行业穿透 → 风格；面板自带三级作用域。 -->
          <div class="mb-6">
            <PositionStructurePanel
              id="nav-structure"
              :portfolio-id="portfolioId"
            />
          </div>

          <!-- 持仓穿透（#870 / #2595）：显式传 portfolio-id，否则拉到的是家庭级数据 -->
          <div class="mb-6">
            <PenetrationPanel
              id="nav-penetration"
              :portfolio-id="portfolioId"
            />
          </div>

          <!-- 组合风格构成（#2603 / #2595 同型）：不传 portfolio-id 会展示全家风格 -->
          <div class="mb-6">
            <PortfolioStylePanel id="nav-style" :portfolio-id="portfolioId" />
          </div>

          <!-- 持仓明细（#1104：盈亏双线 —— 已确认 / 当日预估） -->
          <PortfolioHoldingsCard id="nav-holdings" :holdings="holdings" />

          <!-- #IA 2026-12-16：分析块归投资复盘，组合详情只留配置 / 明细 + 深链入口 -->
          <el-button class="mb-6" plain @click="router.push(analysisRoute)">
            到投资复盘看完整分析
          </el-button>

          <!-- 未归档持仓（ledger_id=null，如探市录入）：就地归档到本组合账户 -->
          <PortfolioUnarchivedCard
            id="nav-unarchived"
            :ledgers="linkedLedgers"
            @archived="fetchHoldings"
          />

          <!-- 关联账户 -->
          <PortfolioLinkedLedgersCard
            id="nav-ledgers"
            :ledgers="linkedLedgers"
          />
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

    <!-- 编辑对话框（拆出的共有组件） -->
    <PortfolioEditDialog
      v-model="editVisible"
      :portfolio="portfolio"
      :linked-ledger-ids="linkedLedgers.map(l => l.id)"
      @saved="fetchDetail"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { IconifyIconOffline } from "@/components/ReIcon";
import {
  getPortfolio,
  deletePortfolio,
  getPortfolioHoldings,
  type PortfolioDetail
} from "@/api/portfolio";
import { getLedgers } from "@/api/ledger";
import CashFlowPanel from "@/components/CashFlowPanel/index.vue";
import MetricCard from "@/components/MetricCard/index.vue";
import MetricGrid from "@/components/MetricGrid/index.vue";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import PageNav from "@/components/PageNav/index.vue";
import PageToc from "@/components/PageToc/index.vue";
import PageSkeleton from "@/components/PageSkeleton/index.vue";
import PenetrationPanel from "@/components/PenetrationPanel/index.vue";
import PnlAttribution from "@/components/PnlAttribution/index.vue";
import PositionStructurePanel from "@/components/PositionStructurePanel/index.vue";
import PortfolioEditDialog from "@/components/PortfolioEditDialog/index.vue";
import PortfolioAllocationSection from "@/views/asset/strategy-config/PortfolioAllocationSection.vue";
import PortfolioExcessTrend from "./portfolioDetail/PortfolioExcessTrend.vue";
import { usePageNav } from "@/composables/usePageNav";
import PortfolioStylePanel from "./PortfolioStylePanel.vue";
import PortfolioReturnCard from "./PortfolioReturnCard.vue";
import PortfolioMoneyFundCard from "./portfolioDetail/PortfolioMoneyFundCard.vue";
import PortfolioHoldingsCard from "./portfolioDetail/PortfolioHoldingsCard.vue";
import PortfolioUnarchivedCard from "./portfolioDetail/PortfolioUnarchivedCard.vue";
import PortfolioLinkedLedgersCard from "./portfolioDetail/PortfolioLinkedLedgersCard.vue";
import { usePortfolioExcess } from "./portfolioDetail/usePortfolioExcess";
import {
  type LinkedLedger,
  type PortfolioHolding,
  unwrapList
} from "./portfolioDetail/portfolioDetailModel";

/**
 * 组合详情页（/asset/portfolios/:id）：页头 + 指标卡 + 导航 + 纵向区块（收益 / 货基 /
 * 资金流 / 归因 / 配置目标 / 结构 / 穿透 / 风格 / 明细 / 未归档 / 账户）。#980 只留骨架。
 * #IA 2026-12-16：重叠度 / 相关性迁入 /analysis，本页保留深链入口。
 * 明细 / 未归档 / 账户由 PortfolioHoldingsCard / PortfolioUnarchivedCard / PortfolioLinkedLedgersCard 自含。
 * 派生文案进 usePortfolioExcess；信封解包 / 排序分页 / 账户文案进 portfolioDetailModel.ts。
 * 结构三面板（PositionStructurePanel / PenetrationPanel / PortfolioStylePanel）收 portfolio-id 走组合口径。
 */
defineOptions({ name: "PortfolioDetail" });

const route = useRoute();
const router = useRouter();

const portfolioId = computed(() => Number(route.params.id));

/** #IA 深链：复盘页按组合档恢复到本组合（scope / scope_id 是 useAnalysisScope 的 queryKeys） */
const analysisRoute = computed(() => ({
  path: "/analysis",
  query: { scope: "portfolio", scope_id: String(portfolioId.value) }
}));

const loading = ref(true);
const portfolio = ref<PortfolioDetail | null>(null);
const linkedLedgers = ref<LinkedLedger[]>([]);

// 持仓相关
const holdings = ref<PortfolioHolding[]>([]);

// 编辑相关
const editVisible = ref(false);

// ---------- 页内导航（2026-10-25）----------
// 纵向区块超一屏，符合 components.md 的 PageToc 判据；scroll-spy 在 usePageNav 里。
const pageMain = ref<HTMLElement>();
const NAV_LABELS: Record<string, string> = {
  "nav-return": "组合收益",
  "nav-money-fund": "货币基金收益",
  "nav-cash-flow": "资金流动",
  "nav-attribution": "收益归因",
  "nav-allocation": "配置目标",
  "nav-structure": "持仓结构",
  "nav-penetration": "持仓穿透",
  "nav-style": "组合风格",
  "nav-holdings": "持仓明细",
  "nav-unarchived": "未归档持仓",
  "nav-ledgers": "关联账户"
};
const {
  items: navItems,
  activeId: navActiveId,
  goTo: goToNavSection
} = usePageNav(pageMain, { labels: NAV_LABELS });

// #871：组合收益（三口径）已拆为 PortfolioReturnCard——自含取数与口径切换，
// 父页只传 portfolioId（#980 上帝页面拆分）。

// ---------- 数据加载 ----------
async function fetchDetail() {
  loading.value = true;
  try {
    const res = await getPortfolio(portfolioId.value);
    portfolio.value = res.data as PortfolioDetail;
    await fetchLinkedLedgers();
  } catch {
    ElMessage.error("加载组合信息失败");
    router.replace("/asset/portfolios");
  } finally {
    loading.value = false;
  }
}

async function fetchLinkedLedgers() {
  try {
    const res = await getLedgers();
    linkedLedgers.value = unwrapList<LinkedLedger>(res).filter(
      l => l.portfolio_id === portfolioId.value
    );
  } catch {
    linkedLedgers.value = [];
  }
  await fetchHoldings();
}

async function fetchHoldings() {
  if (linkedLedgers.value.length === 0) {
    holdings.value = [];
    return;
  }
  try {
    const res = await getPortfolioHoldings(portfolioId.value);
    holdings.value = unwrapList<PortfolioHolding>(res);
  } catch {
    holdings.value = [];
  }
}

// ---------- 区间收益 vs 基准（#2134）----------
const {
  fetchExcess,
  excessState,
  range,
  benchmarkLabel,
  benchmarkCaption,
  excessValue,
  excessColor,
  excessCaption
} = usePortfolioExcess(portfolioId, portfolio);

// ---------- 删除 ----------
async function handleDelete() {
  try {
    await deletePortfolio(portfolioId.value);
    ElMessage.success("组合已删除");
    router.push("/asset/portfolios");
  } catch (e) {
    const err = e as { response?: { data?: { message?: string } } };
    ElMessage.error(err?.response?.data?.message || "删除失败");
  }
}

// ---------- 生命周期 ----------
onMounted(async () => {
  await fetchDetail();
  if (portfolio.value) {
    void fetchExcess(); // #2134 区间收益 vs 基准（近 90 天）
  }
});
</script>

<style scoped>
.portfolio-detail {
  /* 继承全局字体 token，避免与站内其它页面字体不一致（design-tokens.css --font-ui） */
  font-family: var(--font-ui);

  /* 数字等宽对齐：消除金额/收益率宽度抖动（design.md「数字等宽对齐」） */
  font-variant-numeric: tabular-nums;
}

/* 页内导航两级布局（components.md PageToc）：<xl 单列（胶囊在正文上方整条横跨）；
   xl+ 主列 + 160px 右目录 rail，列间距 20px（产品详情页同款宽度账）。 */
.portfolio-detail__body {
  display: flex;
  gap: var(--space-5);
}

.portfolio-detail__main {
  flex: 1;
  min-width: 0;
}

/* XIRR 指标区：组合收益卡与组合货基卡共用——两张卡都已拆为子组件（#980），
   跨子组件的规则统一用 :deep() 包裹（作用域仍限定在本页树内，
   welcome/index.vue 同款约定）。注意：搬进任一张卡都会让另一张失去样式。 */
:deep(.xirr-grid) {
  display: flex;
  gap: var(--space-5);
  align-items: center;
}

:deep(.xirr-item) {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

:deep(.xirr-item--ml) {
  margin-left: auto;
}

:deep(.xirr-label) {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

:deep(.xirr-value) {
  font-size: var(--text-body);
  font-weight: 700;
  color: var(--text-primary);
}

:deep(.xirr-value--lg) {
  font-size: var(--text-display);
  font-weight: 700;
  line-height: 1.1;
}

:deep(.xirr-empty) {
  padding: var(--space-compact);
  color: var(--text-tertiary-ink);
  text-align: center;
}
</style>
