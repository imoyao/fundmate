<template>
  <div
    class="welcome-container p-4 md:p-8 min-h-full"
    :style="{ backgroundColor: 'var(--bg-page)' }"
  >
    <!-- 顶部欢迎语（规范：docs/design/welcome-greeting-spec.md v1.2） -->
    <WelcomeGreeting
      :welcome-state="welcomeState"
      :unread-banner="unreadBanner"
      :user-title="userTitle"
      :greeting-text="greetingText"
      :record-days="recordDays"
      :ticker-index="tickerIndex"
      :current-home-message="currentHomeMessage"
    />

    <!-- ===== 第一排：最新收益卡（2026-11-03 用户拍板：hero 换成当日收益） ===== -->
    <!-- #2034：不再透传 distributions——首页资产看板的结构环形图已移除，
         结构拆解归资产总览（见 page-split-welcome-vs-panorama-2026-08-13.md）。
         当日收益的数据由卡片自己取（`/api/summary/today-pnl/`），summary 只提供
         底注的家庭净资产 / 总负债——两层刻度分开取，互不阻塞。 -->
    <WelcomeAssetBoard
      ref="assetBoardRef"
      :summary="summary"
      :summary-error="summaryError"
      @retry="onRetryAsset"
    />

    <!-- ===== 第二排：年化收益追踪 + 市场温度（同一层级） ===== -->
    <WelcomeXirrTemperature
      v-model:includeCashEquivalents="includeCashEquivalents"
      :portfolio-xirr="portfolioXirr"
      :composite-temperature="compositeTemperature"
      :temperature-bands="temperatureBands"
      :temperature-conclusion="temperatureConclusion"
      :band-pill-style="bandPillStyle"
      :error="xirrError"
      @change="fetchXirr"
      @retry="onRetryAsset"
    />

    <!-- ===== 第三排：收益日历（#1812，满宽 12 列）=====
         日频派生洞察按分层原则放首页看板；满宽是硬约束（7 列月历 + 格内双信息）。 -->
    <div class="mb-8">
      <PnlCalendar />
    </div>

    <!-- ===== 第四排：持仓市值最大资产（含「添加自选」弹窗）===== -->
    <WelcomeWatchlistSection />

    <!-- ===== 第四排：财务晴雨表 + 心理账户（统一 12 列栅格 + 等宽右栏） ===== -->
    <WelcomeFinanceFeed
      :signal-items="signalItems"
      :signal-loading="signalLoading"
      :signal-error="signalError"
      :signal-empty-kind="signalEmptyKind"
      :signal-total="signalTotal"
      :mental-account-view="mentalAccountView"
      :loading="mentalAccountLoading"
      :error="mentalAccountError"
      :financial-health-view="financialHealthView"
      :health-loading="healthLoading"
      :health-error="healthError"
      @retry="fetchDistributions"
      @retry-health="fetchFinancialHealth"
      @retry-signal="loadSignalFeed"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from "vue";
import { usePageRefresh } from "@/composables/usePageRefresh";
import PnlCalendar from "@/components/PnlCalendar/index.vue";
import WelcomeGreeting from "./components/WelcomeGreeting.vue";
import WelcomeAssetBoard from "./components/WelcomeAssetBoard.vue";
import WelcomeXirrTemperature from "./components/WelcomeXirrTemperature.vue";
import WelcomeFinanceFeed from "./components/WelcomeFinanceFeed.vue";
import WelcomeWatchlistSection from "./components/WelcomeWatchlistSection.vue";
import { useWelcomeData } from "./composables/useWelcomeData";
import { useStrategySignalFeed } from "@/composables/useStrategySignalFeed";

defineOptions({
  name: "Welcome"
});

// 页面状态单体：欢迎语 / 播报 / 汇总 / XIRR / 温度 / 派生列表（#980 拆分）
const {
  summary,
  portfolioXirr,
  includeCashEquivalents,
  recordDays,
  welcomeState,
  greetingText,
  userTitle,
  unreadBanner,
  tickerIndex,
  currentHomeMessage,
  startTicker,
  compositeTemperature,
  temperatureBands,
  temperatureConclusion,
  bandPillStyle,
  mentalAccountView,
  mentalAccountLoading,
  mentalAccountError,
  financialHealthView,
  healthLoading,
  healthError,
  fetchFinancialHealth,
  fetchSummary,
  fetchXirr,
  fetchTemperature,
  fetchRecordStats,
  fetchUnreadNotifications,
  fetchDistributions,
  summaryError,
  xirrError,
  retryAssetLoad
} = useWelcomeData();

// 策略信号（消息中心 / 首页 / 详情页共用）：首页只取前 3 条，
// 与上面的首屏请求并行发起，不 await 在关键路径上。
const {
  loading: signalLoading,
  error: signalError,
  items: signalItems,
  total: signalTotal,
  emptyKind: signalEmptyKind,
  load: loadSignalFeed
} = useStrategySignalFeed(3);

// 资产分布饼图：echarts 实例在 WelcomeAssetBoard 内，汇总数据就绪后经其 expose 的 render 首绘
const assetBoardRef = ref<InstanceType<typeof WelcomeAssetBoard> | null>(null);

// 资产关键数据重试（#1832）：重拉汇总 + 年化。
// 饼图重绘不再需要显式调用——图表收敛到 AssetAllocationDonut 后（#1902），
// 组件自己 watch data 重绘，props 变化即触发。
const onRetryAsset = async () => {
  await retryAssetLoad();
};

// 记账 / 导入等写操作完成后，汇总与年化不能停在上一轮数字；
// 五笔钱分布同理——在账户页录一笔现金回来，首页不该还显示上一轮的空档。
usePageRefresh(() => {
  void retryAssetLoad();
  void fetchDistributions();
  void fetchFinancialHealth();
  void loadSignalFeed();
});

// ===== 生命周期（顺序与拆分前一致：汇总 → 其余并行；ticker 清理在 composable 内） =====
onMounted(() => {
  fetchSummary();
  fetchXirr();
  fetchTemperature();
  fetchRecordStats();
  fetchUnreadNotifications();
  // 心理账户卡唯一数据源（#3115 D4）；与上面几个并行，不排在汇总之后
  fetchDistributions();
  // 财务晴雨表四项（#3165）：summary 由 fetchSummary 并行拉取，类现金占比
  // 的分母在摘要返回后由 computed 补上，不需等待顺序。
  void fetchFinancialHealth();
  void loadSignalFeed();
  startTicker();
});
</script>

<style lang="scss" scoped>
/* 跨子组件的深度样式与 fade-up 动画都收在这个 partial 里（#980 批 B10）。
   注意 `:deep()` 的 scope id 来自本文件，partial 只是被 `@use` 内联进来。 */
@use "./styles/welcome-deep";
</style>
