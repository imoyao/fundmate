<template>
  <div
    class="panorama p-4 md:p-6 min-h-full"
    :style="{ backgroundColor: 'var(--bg-page)' }"
  >
    <!-- 页面标题 -->
    <div class="mb-6 flex justify-between items-center">
      <div>
        <h2
          class="text-2xl font-bold"
          :style="{ color: 'var(--text-primary)' }"
        >
          资产总览
        </h2>
        <p class="text-sm mt-1" :style="{ color: 'var(--text-tertiary-ink)' }">
          多维度审视你的财富版图
        </p>
      </div>
      <div class="flex items-center gap-2">
        <!-- #1798：/analysis 的静态入口（路由名跳转，拍平后最稳妥）。
             #2150：文案随页面标题改名（智能分析 → 复盘），否则用户点「智能分析」过去的
             页面标题写着「复盘」，会以为自己走错了。
             2026-10-30：随侧边栏「菜单标题统一 4 字」再改一次（复盘 → 投资复盘），
             三处（路由 title / 本按钮 / 目标页 h1）必须同步，否则侧边栏与页头两个名字。
             2026-12-31：反向那条指路条已删（owner 拍板，页面不自留导航条），本按钮保留。 -->
        <el-button @click="$router.push({ name: 'AssetAnalysis' })">
          <IconifyIconOffline icon="ep:data-analysis" class="mr-1" /> 投资复盘
        </el-button>
        <el-button :loading="loading" @click="fetchData">
          <IconifyIconOffline icon="ep:refresh" class="mr-1" /> 刷新
        </el-button>
        <!-- #1016：持仓全景长图海报，数据取自本页已加载的 summary/distributions -->
        <SharePosterDialog
          :total-assets="totalAssets"
          :total-liabilities="totalLiabilities"
          :net-assets="netAssets"
          :total-pnl="totalPnl"
          :distributions="distributions"
        />
      </div>
    </div>

    <!-- 总览大卡片（含资产大类构成柱状图）；#3862：汇总失败整卡换错误态，不显示 0 -->
    <ErrorState
      v-if="summaryError"
      class="mb-6"
      kind="error"
      message="资产汇总加载失败"
      hint="点击右上「刷新」重试"
      @retry="fetchData"
    />
    <OverviewSummaryCard
      v-else
      class="mb-6"
      :total-assets="totalAssets"
      :total-liabilities="totalLiabilities"
      :net-assets="netAssets"
      :total-pnl="totalPnl"
      :latest-snapshot="latestSnapshot"
      :distributions="distributions"
    />

    <!-- 桑基图 -->
    <div
      class="rounded-2xl p-6 mb-4"
      :style="{
        backgroundColor: 'var(--bg-card)',
        boxShadow: 'var(--shadow-raised)',
        border: '1px solid var(--border-light)'
      }"
    >
      <div class="flex items-center justify-between mb-4">
        <h3 class="font-semibold" :style="{ color: 'var(--text-primary)' }">
          资产构成流向
        </h3>
        <SegmentedControl
          v-model="sankeyDisplayMode"
          :options="sankeyDisplayOptions"
          size="small"
          aria-label="资产构成流向展示口径"
        />
      </div>
      <ErrorState
        v-if="sankeyError"
        kind="error"
        message="资产构成流向加载失败"
        hint="点击右上「刷新」重试"
        @retry="fetchData"
      />
      <SankeyChart
        v-else
        :data="sankeyData"
        :display-mode="sankeyDisplayMode"
      />
    </div>

    <!-- 基金风格分布（#2628）：家庭级、按持仓市值加权；无箱体的持仓进「未覆盖」不补 0 -->
    <StyleDistributionCard />

    <!-- 持仓小贴士（2026-11-30 自「全面盘点 → 策略洞察」迁入）：
         它评的是**结构**——集中度 / 分散度 / 行业敞口 / 风格偏斜 / 单日回撤，
         其中前四项正是本页上方那几张结构图的「算不算偏」。结论必须贴着它所评判的
         数字，否则用户读到「行业敞口偏斜」还得跑去另一页找行业分布。
         放这里不违反「概览 = 纯读」：本卡只读规则结论，零写库（与目标配比相反）。 -->
    <RuleTipsCard class="mt-4" />

    <!-- 「资产透视」区块（原 `AssetInsightPanel`）已于 #2034 收尾时**删除**：
         它的两张环形图，标题与数据字段各有对不上的地方（#2032）——
         左图写「资产分布」而画的是产品类型（`type_distribution`），
         右图写「基金类型分布」而画的是五笔钱 / 配置目标（`allocation_distribution`）；
         而这两套数据在本页下方「多维视图」里各有**标题与字段对得上**的视图
         （「产品类型」「配置目标」）。留着就是同一份数据在首屏重复第二遍，
         且名字叫错——本卡（#2034）处理的正是「同一口径画两遍」这一形态。 -->

    <!-- 多维视图表格 -->
    <div
      class="rounded-2xl p-6"
      :style="{
        backgroundColor: 'var(--bg-card)',
        boxShadow: 'var(--shadow-raised)',
        border: '1px solid var(--border-light)'
      }"
    >
      <div class="flex items-center justify-between mb-5">
        <SegmentedControl
          v-model="detailView"
          :options="detailViewOptions"
          aria-label="多维视图切换"
        />
        <el-button
          v-if="detailView === 'account'"
          text
          size="small"
          @click="$router.push('/asset/ledgers')"
        >
          管理账户
        </el-button>
      </div>

      <CategoryBalanceTable
        v-if="detailView === 'category'"
        :distributions="distributions"
        :total-assets="totalAssets"
        :total-liabilities="totalLiabilities"
      />
      <DetailGroupList
        v-else
        :detail-view="detailView"
        :total-assets="totalAssets"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import type { SankeyPayload, SummaryPayload } from "./panoramaTypes";
import { ref, onMounted } from "vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import ErrorState from "@/components/ErrorState/index.vue";
import SankeyChart from "@/components/Charts/SankeyChart.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import OverviewSummaryCard from "./components/OverviewSummaryCard.vue";
import CategoryBalanceTable from "./components/CategoryBalanceTable.vue";
import DetailGroupList from "./components/DetailGroupList.vue";
import StyleDistributionCard from "@/components/StyleDistributionCard/index.vue";
import RuleTipsCard from "./components/RuleTipsCard.vue";
import SharePosterDialog from "./components/SharePosterDialog.vue";
import {
  getSummary,
  getSankeyData,
  getDistributions,
  getSnapshots,
  postSnapshot,
  type AssetSnapshotItem,
  type DistributionsData
} from "@/api/summary";

defineOptions({ name: "AssetPanorama" });

const totalAssets = ref(0);
const totalLiabilities = ref(0);
// #119 / #2883：净资产取 /api/summary/ 的 net_assets_cny 直出，页面层不做减法
const netAssets = ref(0);
const totalPnl = ref(0);
// 不用 `any`：distributions 是后端下发的固定结构，`any` 会让下游三个消费方
// （摘要卡 / 分类表 / 分组列表）都失去类型检查。字段口径见 `DistributionsData`。
const distributions = ref<DistributionsData | null>(null);
const sankeyData = ref<{ nodes: unknown[]; links: unknown[] }>({
  nodes: [],
  links: []
});
const loading = ref(false);
// 最新资产快照（惰性记录 + 同比展示）；积累期无历史时相关字段为 null
const latestSnapshot = ref<AssetSnapshotItem | null>(null);
/** 汇总失败（#3862）：整卡换错误态，金额不再渲染成 0 误导资产判断 */
const summaryError = ref(false);
/** 桑基失败（#3862）：只让流向块进错误态，其余区块照常 */
const sankeyError = ref(false);

/** 桑基图展示口径；选项数组显式标注取值类型，供 SegmentedControl 泛型推断（否则数组字面量会把 value 拓宽成 string） */
type SankeyDisplayMode = "amount" | "percent" | "hidden";

const sankeyDisplayMode = ref<SankeyDisplayMode>("amount");
const detailView = ref("category");

const sankeyDisplayOptions: { label: string; value: SankeyDisplayMode }[] = [
  { label: "金额", value: "amount" },
  { label: "比例", value: "percent" },
  { label: "隐藏金额", value: "hidden" }
];

const detailViewOptions = [
  { label: "资产大类", value: "category" },
  { label: "产品类型", value: "type" },
  { label: "账户", value: "account" },
  { label: "配置目标", value: "allocation" }
];

async function fetchData() {
  loading.value = true;
  summaryError.value = false;
  sankeyError.value = false;
  // #3862：allSettled 让四个接口互不拖累——任一失败只让对应区块进错误态，
  // 不再整体 catch 后把其余区块渲染成初始 0 / 空。
  const [sumR, sankeyR, distR, snapR] = await Promise.allSettled([
    getSummary(),
    getSankeyData(),
    getDistributions(),
    getSnapshots()
  ]);

  // 汇总：失败不把金额写成 0，整卡换错误态（净资产 0 会误导资产判断）
  if (sumR.status === "fulfilled") {
    const summary = (sumR.value as { data?: SummaryPayload } | null)?.data;
    totalAssets.value = summary?.total_assets_cny ?? 0;
    totalLiabilities.value = summary?.total_liabilities_cny ?? 0;
    netAssets.value = summary?.net_assets_cny ?? 0;
    totalPnl.value = summary?.total_pnl_cny ?? 0;
  } else {
    summaryError.value = true;
  }

  // 桑基：独立错误态
  if (sankeyR.status === "fulfilled") {
    const sankData = (sankeyR.value as { data?: unknown } | null)?.data;
    const sankeyRaw: SankeyPayload =
      sankData && typeof sankData === "object"
        ? (sankData as SankeyPayload)
        : {};
    sankeyData.value = {
      nodes: sankeyRaw.nodes || [],
      links: sankeyRaw.links || []
    };
  } else {
    sankeyError.value = true;
  }

  // 分布 / 快照：失败降级为 null（非致命），多维表格与同比退化为空而非报错
  distributions.value =
    distR.status === "fulfilled"
      ? ((distR.value as { data?: DistributionsData } | null)?.data ?? null)
      : null;
  if (snapR.status === "fulfilled") {
    const snapRaw = (
      snapR.value as {
        data?: AssetSnapshotItem[] | { data?: AssetSnapshotItem[] };
      } | null
    )?.data;
    const snapList: AssetSnapshotItem[] = Array.isArray(snapRaw)
      ? snapRaw
      : snapRaw?.data || [];
    latestSnapshot.value = snapList[snapList.length - 1] || null;
  } else {
    latestSnapshot.value = null;
  }

  loading.value = false;
}

onMounted(() => {
  fetchData();
  // 后台每日调度器(daily-snapshot.yml, 北京凌晨01:00)已负责落账；此处仅作可观测的补写兜底
  // 验收#1182-②：失败打印告警，不再静默吞异常
  // 每日去重（#1324 review）：前端按日期打标记，避免每次进入页面都打接口造成无谓压力
  // 用本地日期（非 toISOString 的 UTC 日期）：UTC+8 用户在本地 00:00–07:59 会落入上一 UTC 日，
  // 导致同自然日去重键错位、兜底快照重复触发（#1330 review）
  const now = new Date();
  const localDate = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  const snapKey = `snapshot_fallback_${localDate}`;
  let postedToday = false;
  try {
    postedToday = !!localStorage.getItem(snapKey);
  } catch {
    /* 隐私模式 localStorage 不可用，降级为每次兜底补写 */
  }
  if (!postedToday) {
    try {
      localStorage.setItem(snapKey, "1");
    } catch {
      /* 同上，忽略 */
    }
    postSnapshot().catch(e =>
      console.warn("[snapshot] 惰性快照失败(后台定时任务将补写):", e)
    );
  }
});
</script>
