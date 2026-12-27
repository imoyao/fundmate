<!-- frontend/src/views/explore/index.vue -->
<!--
  探市页（免登录沙盒，站点唯一市场入口，D4）。方案 D：原独立温度计页收敛为档位切换，
  档位与 ?view= 查询参数双向同步（usePanelSwitch）；旧 ?view=emotion 回落深度档，
  2026-12-16 新增 ?focus=emotion|asset 区块深链、映射收口在 resolveFocus。
  本文件只做编排（#980）：档位切换在 usePanelSwitch，观察列表在 useExploreWatchlist，
  温度在 useTemperatureOverview，提示卡片拆成 exploreView/ 下的片段组件。
-->
<template>
  <div class="explore-page">
    <!-- ===== 顶部导航（公共组件） ===== -->
    <MarketHeader
      :logo="MARKET_LOGO"
      badge="探市"
      :navs="headerNavs"
      @logo-click="onLogoClick"
    />

    <!-- 页面统一页头（PageHeaderBar）：副标题 + 数据更新时间胶囊。
         H1「探市」视觉隐藏（hide-title）但保留语义：页面身份已由上方 MarketHeader 的
         badge「探市」表达，再显示 32px 大标题会重复（owner 2026-12-16 反馈）。
         更新时间与「综合温度」卡同源（temperature/overview 的 updated_at），不另取一份。 -->
    <PageHeaderBar
      title="探市"
      hide-title
      subtitle="汇总市场温度、行业冷热与指数快照，辅助判断当前的布局方向"
      :updated-at="headerUpdatedAt"
    >
      <!-- 深度档页内导航：复用 PageTocMenu 悬浮下拉，仅深度档显示 -->
      <template #action>
        <ExploreDetailToc v-if="activePanel === 'detail'" />
      </template>
    </PageHeaderBar>

    <!-- ===== 档位切换（分组胶囊 Tab，design.md 规范） ===== -->
    <ExplorePanelSwitch :active-panel="activePanel" @switch="switchPanel" />

    <!-- ============================================================ -->
    <!-- 概览档：温度锚点 + 指数快照 + 观察列表（漏斗主体）            -->
    <!-- ============================================================ -->
    <!-- 常驻渲染：切档只切显示（v-show），不卸载重挂 —— 两档的 onMounted 都会取数，用 v-if 会让每次切档都重打一遍接口 -->
    <div
      v-show="activePanel === 'overview'"
      id="panel-overview"
      role="tabpanel"
      aria-labelledby="panel-tab-overview"
    >
      <ExploreTemperatureDashboard
        :gauge-visible="activePanel === 'overview'"
        @go-detail="switchPanel('detail')"
        @go-etf="switchPanel('etf')"
      />

      <!-- 添加/观察栏（仅未登录渲染） -->
      <ExploreAddSection
        v-if="!isAuthenticated"
        id="add-section"
        :add-holding="addHolding"
        :quotes-map="quotesMap"
      />

      <ExploreWatchlistTable
        :rows="tableData"
        :loading="loading"
        :total-count="totalCount"
        :is-pure-observation-mode="isPureObservationMode"
        :summary="summary"
        :status-class="statusClass"
        :status-text="statusText"
        :refresh-interval="refreshInterval"
        :last-update-time="lastUpdateTime"
        @remove="handleRemove"
        @jump="handleJump"
        @favorite="handleFavorite"
        @refresh="manualRefresh"
        @interval-change="setRefreshInterval"
      />

      <!-- 匿名用户转化区（#822 todo1）：注册 CTA / 损失厌恶文案 -->
      <!-- #1546 T2.2：位置从「观察列表之前」移到之后——访客先看目的内容，再看注册转化 -->
      <ExploreConvBanner v-if="!isAuthenticated" @login="goToLogin" />

      <!-- 已登录：引导去自选页（探市只做展示与观察，管理能力收敛到登录后的自选） -->
      <!-- 可关闭且关闭后永久生效（localStorage）——避免常驻提示反复打扰 -->
      <ExploreAuthGuide
        v-if="isAuthenticated && !authGuidePref.dismissed"
        @watchlist="goToWatchlist"
        @dismiss="dismissAuthGuide"
      />

      <!-- ============================================================ -->
      <!-- 大类资产观察入口（#1671 方案 b，决策见该 issue）                -->
      <!-- 区块本体已移入「深度」档，概览档只留这一行轻量入口：            -->
      <!-- 既让概览档聚焦（温度锚点 + 观察列表），又不丢这个能力的发现性。 -->
      <!-- 点击后切到深度档、滚动定位到该区块，并直接以展开态渲染。        -->
      <!-- ============================================================ -->
      <ExploreAssetEntry @open="goAssetOverview" />
    </div>

    <!-- ============================================================ -->
    <!-- 深度档：完整温度画像（由原温度计页迁移而来）                  -->
    <!-- ============================================================ -->
    <!-- 首次进入才挂载（其 onMounted 会打 4 个接口），此后常驻只切显示 -->
    <ExploreDetailPanel
      v-if="detailMounted"
      v-show="activePanel === 'detail'"
      id="panel-detail"
      role="tabpanel"
      aria-labelledby="panel-tab-detail"
      :gauge-visible="activePanel === 'detail'"
      :asset-expanded="assetAutoExpand"
    />

    <!-- ============================================================ -->
    <!-- 国家队ETF 档：汪汪队宽基ETF份额跟踪（funddb 主源 + da.cony.fun 兜底） -->
    <!-- ============================================================ -->
    <ExploreNationalTeamEtfPanel
      v-if="etfMounted"
      v-show="activePanel === 'etf'"
      id="panel-etf"
      role="tabpanel"
      aria-labelledby="panel-tab-etf"
    />

    <!-- 基金池优选档：第三方公开榜单只读呈现，首次进入才挂载 -->
    <ExploreFundPoolPanel
      v-if="fundpoolMounted"
      v-show="activePanel === 'fundpool'"
      id="panel-fundpool"
      role="tabpanel"
      aria-labelledby="panel-tab-fundpool"
    />

    <!-- 黑马候选档：季度预计算缓存只读呈现，首次进入才挂载 -->
    <ExploreBlackhorsePanel
      v-if="blackhorseMounted"
      v-show="activePanel === 'blackhorse'"
      id="panel-blackhorse"
      role="tabpanel"
      aria-labelledby="panel-tab-blackhorse"
    />

    <!-- ============================================================ -->
    <!-- 底部（公共组件）：数据来源 + 免责声明                         -->
    <!-- ============================================================ -->
    <PageFooter
      revisit-text="离开前，你可以："
      :revisit-items="[
        '回看温度与行业冷热的计算口径',
        '把当前市场冷热记录下来，做纵向对比',
        '关注公众号获取更多市场监测解读'
      ]"
      :sources="footerSources"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, nextTick, onMounted, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { PREFERENCE_KEYS } from "@/api/preferenceKeys";
import { useSyncedPreference } from "@/composables/useSyncedPreference";
import MarketHeader from "@/components/MarketHeader/index.vue";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import PageFooter from "@/components/PageFooter/index.vue";
import {
  MARKET_LOGO,
  useMarketHeaderNavs
} from "@/components/MarketHeader/config";
import { buildMarketFooterSources } from "@/components/MarketFooter/config";
import { useAuthState } from "@/composables/useAuthState";
import { useTemperatureOverview } from "@/composables/temperature/useTemperatureOverview";
import ExploreTemperatureDashboard from "./components/ExploreTemperatureDashboard.vue";
import ExploreDetailPanel from "./components/ExploreDetailPanel.vue";
import ExploreNationalTeamEtfPanel from "./components/ExploreNationalTeamEtfPanel.vue";
import { useExploreWatchlist } from "./composables/useExploreWatchlist";
import { usePanelSwitch, resolveFocus } from "./exploreView/usePanelSwitch";
import ExplorePanelSwitch from "./exploreView/ExplorePanelSwitch.vue";
import ExploreConvBanner from "./exploreView/ExploreConvBanner.vue";
import ExploreAuthGuide from "./exploreView/ExploreAuthGuide.vue";
import ExploreAssetEntry from "./exploreView/ExploreAssetEntry.vue";
import ExploreFundPoolPanel from "./exploreView/ExploreFundPoolPanel.vue";
import ExploreBlackhorsePanel from "./exploreView/ExploreBlackhorsePanel.vue";
import ExploreDetailToc from "./exploreView/ExploreDetailToc.vue";

defineOptions({
  name: "ExplorePage"
});

// 登录态感知（探市免登录页，D4）
const { isAuthenticated } = useAuthState();

/**
 * 登录后引导条（「已登录，可前往自选页管理资产」）可手动关闭，关闭后不再打扰。
 *
 * 2026-12-15 上云（方案 B）：banner 是**登录后才显示**的，身份在服务端，
 * 「我看过」却记在浏览器里——磁盘紧张时 Chromium 驱逐站点存储，关闭态丢失，
 * 用户就反复被打扰（这就是 banner「频繁出现」的根因）。现在走
 * useSyncedPreference：本地 localStorage 缓存（同步首读不闪现）+
 * 云端 user_preferences（key 见 api/preferenceKeys.ts 登记表），
 * 关闭动作即双写，换设备/换浏览器/本地被驱逐都不再复发。
 *
 * 本地键保留旧版 `explore:auth-guide-dismissed:v1`（裸布尔按 ts=0 兼容读取，
 * 老用户已关闭的状态无感迁移）；云端键不带版本段，语义重置时才加 -v2。
 */
const AUTH_GUIDE_DISMISS_KEY = "explore:auth-guide-dismissed:v1";

/** 偏好值形态：user_preferences 通道契约要求 JSON 对象（标量会被 422 拒收），
 *  故关闭态包一层 `{ dismissed }` 而不是裸布尔。 */
interface AuthGuidePref {
  dismissed: boolean;
}

const {
  value: authGuidePref,
  save: saveAuthGuidePref,
  load: loadAuthGuidePref
} = useSyncedPreference<AuthGuidePref>({
  cloudKey: PREFERENCE_KEYS.EXPLORE_AUTH_GUIDE_DISMISSED,
  localKey: AUTH_GUIDE_DISMISS_KEY,
  store: "localStorage",
  // 信封值 = { dismissed }；旧版 useLocalStorage 写的裸布尔兼容读取（ts=0，
  // 云端有值必胜，云端无值则迁移上云）
  normalize: raw => {
    if (raw && typeof raw === "object" && !Array.isArray(raw)) {
      const d = (raw as AuthGuidePref).dismissed;
      return typeof d === "boolean" ? { dismissed: d } : null;
    }
    if (typeof raw === "boolean") return { dismissed: raw };
    return null;
  },
  defaultValue: { dismissed: false }
});
void loadAuthGuidePref();
const dismissAuthGuide = () => {
  saveAuthGuidePref({ dismissed: true });
};

const route = useRoute();
const router = useRouter();

// ================================================================
// 档位切换：概览 / 深度 / 国家队ETF / 基金池优选，与 ?view= 双向同步（见 usePanelSwitch）
// ================================================================
const { activePanel, switchPanel } = usePanelSwitch({ route, router });

/**
 * 档位内容「常驻」策略（见 #980）：切档只切显示、不卸载组件 ——
 * 各档 onMounted 各自取数，v-if 卸载重挂会每次切档重打接口。
 * 深度档额外用 detailMounted 做「首次进入才挂载」（取数更重，不进不请求）；
 * 概览档是首屏，直接常驻。
 */
const detailMounted = ref(activePanel.value === "detail");

/**
 * 「国家队ETF」档同样懒挂载（etfMounted）：它要打第三方公开源（funddb 每日看板 + da.cony.fun
 * 兜底），用户不进该档就不该产生这些跨域请求；首次进入才挂载、之后常驻只切显示（v-show）。
 */
const etfMounted = ref(activePanel.value === "etf");
const fundpoolMounted = ref(activePanel.value === "fundpool");
const blackhorseMounted = ref(activePanel.value === "blackhorse");

watch(activePanel, val => {
  if (val === "detail") detailMounted.value = true;
  if (val === "etf") etfMounted.value = true;
  if (val === "fundpool") fundpoolMounted.value = true;
  if (val === "blackhorse") blackhorseMounted.value = true;
});

// ================================================================
// 观察列表：数据与行为收口在 composable（见 #980 第三步）
// ================================================================
const {
  addHolding,
  quotesMap,
  tableData,
  loading,
  totalCount,
  isPureObservationMode,
  summary,
  statusClass,
  statusText,
  refreshInterval,
  lastUpdateTime,
  setRefreshInterval,
  manualRefresh,
  startRealtime,
  handleRemove,
  handleJump,
  handleFavorite
} = useExploreWatchlist(router);

// ================================================================
// Header / Footer 公共组件数据
// ================================================================
const headerNavs = useMarketHeaderNavs();

// 来源链接直接取温度 composable（单例）：不依赖概览档组件的挂载状态，
// 切到深度档时 footer 来源条不会因组件卸载而变空。
const { overview, links } = useTemperatureOverview();
const footerSources = computed(() => buildMarketFooterSources(links.value));

// 页头「更新时间」胶囊：与「综合温度」卡同源（temperature/overview 的 updated_at），
// 后端格式为 "YYYY-MM-DD HH:MM:SS"；后缀「更新」沿用 PageHeaderBar 的 prop 约定。
const headerUpdatedAt = computed(() =>
  overview.value?.updated_at ? `${overview.value.updated_at} 更新` : ""
);

// ================================================================
// 页面导航（页面编排职责，留在页面内）
// ================================================================
const goToWatchlist = () => {
  router.push("/watchlist");
};

const goToLogin = () => {
  router.push("/login");
};

/**
 * 概览档「大类资产观察」入口（#1671 方案 b）：切到深度档并滚动定位到该区块。
 *
 * 深度档是「首次进入才挂载」（detailMounted），挂载可能晚一帧——所以先 nextTick
 * 再补一个 requestAnimationFrame，两次都调幂等的 scrollIntoView，避免首次点击时
 * 因 DOM 尚未挂载而定位落空。assetAutoExpand 让区块直接以展开态渲染，省掉
 * 「跳过来还得再点一次展开」。
 */
const assetAutoExpand = ref(false);
const goAssetOverview = () => {
  assetAutoExpand.value = true;
  switchPanel("detail");
  const scrollToAsset = () => {
    document.getElementById("asset-overview-anchor")?.scrollIntoView({
      behavior: "smooth",
      block: "start"
    });
  };
  nextTick(() => {
    scrollToAsset();
    requestAnimationFrame(scrollToAsset);
  });
};

// logo 点击：登录态感知路由（#822 todo3）
// 已登录 → 工作台 /welcome；未登录 → 探市首页 /explore
const onLogoClick = () => {
  router.push(isAuthenticated.value ? "/welcome" : "/explore");
};

/**
 * 区块深链定位（2026-12-16 场景融合）：`?focus=emotion|asset` 让系统侧一点
 * 直达深度档的具体区块。同时兼容旧 `?view=emotion`（2026-12-15 恐贪并入深度档
 * 前的链接）——它等价于 focus=emotion。
 *
 * 深度档懒挂载（detailMounted）可能晚一帧，故与 goAssetOverview 同款双次定位：
 * nextTick + requestAnimationFrame，scrollIntoView 幂等，落空一次还有第二次。
 */
const scrollToFocus = (anchorId: string) => {
  const scroll = () =>
    document.getElementById(anchorId)?.scrollIntoView({
      behavior: "smooth",
      block: "start"
    });
  nextTick(() => {
    scroll();
    requestAnimationFrame(scroll);
  });
};

const applyFocus = () => {
  // 旧链接优先兼容：?view=emotion 归一到 detail 后由这里定位到情绪区块
  const raw = route.query.view === "emotion" ? "emotion" : route.query.focus;
  const target = resolveFocus(raw);
  if (!target) return;
  if (target.panel === "detail") assetAutoExpand.value = false;
  switchPanel(target.panel);
  scrollToFocus(target.anchorId);
};

// ================================================================
// 生命周期
// ================================================================
onMounted(() => {
  startRealtime();
  applyFocus();
});

// 同页 query 变化（如从系统标签带 ?focus= 进来、或在页内改 URL）也重新定位
watch(() => route.query.focus, applyFocus);
</script>

<style lang="scss" scoped>
.explore-page {
  min-height: 100vh;
  background: var(--bg-page);
}
</style>
