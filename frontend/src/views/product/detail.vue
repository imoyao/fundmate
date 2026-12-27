<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import CardBlock from "@/components/CardBlock/index.vue";
import ErrorState from "@/components/ErrorState/index.vue";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import PageSkeleton from "@/components/PageSkeleton/index.vue";
import RealtimeEstimateToggle from "@/components/RealtimeEstimateToggle/index.vue";
import { assetTypeLabel, useEnumLabels } from "@/composables/useEnumLabels";
import { useRealtimeQuotes } from "@/composables/useRealtimeQuotes";
import { resolveProduct, type ProductResolveResult } from "@/api/products";
import { errorStatusOf } from "@/utils/errorMessage";
import { isDetailAssetType, parseProductRef } from "@/utils/productIdentity";
import PageTocMenu from "@/components/PageTocMenu/index.vue";
import ProductDetailSections from "./components/ProductDetailSections.vue";
import ProductWatchToggle from "./components/ProductWatchToggle.vue";
import CompareToggle from "@/components/CompareToggle/index.vue";
import { COMPARE_KINDS, type CompareKind } from "@/composables/compareBasket";
import ProductAlertButton from "./components/ProductAlertButton.vue";
import ProductAskButton from "./components/ProductAskButton.vue";
import { useProductPageNav } from "./composables/useProductPageNav";
import { useSkeletonThreshold } from "@/composables/useSkeletonThreshold";
import { recordRecentProduct } from "./components/recentProducts";

/**
 * 产品详情页骨架（#1964 · 设计 §4 / §8）。
 *
 * 与 router/modules/product.ts 的 name: "ProductDetail" 逐字一致，
 * 否则 keep-alive 命中不到（从自选 / 持仓来回切详情要保住状态）。
 */
defineOptions({ name: "ProductDetail" });

const router = useRouter();
const loading = ref(false);
// 骨架屏 200ms 阈值（components.md PageSkeleton 铁律4）：快请求跳过骨架屏，避免闪屏
const { showSkeleton, startSkeleton, settleSkeleton } = useSkeletonThreshold();
const notFound = ref(false);
const product = ref<ProductResolveResult | null>(null);
/** 网络失败 / 超时（#3857）：与「未收录」区分，可重试；不写进 notFound 空态 */
const loadError = ref(false);

/** 区块容器（锚点扫描与 MutationObserver 的挂载点，见 useProductPageNav） */
const pageMain = ref<HTMLElement>();

// 页内导航（#1968 子卡，2026-11 形态变更）：页头右上角下拉（PageTocMenu）。
// state / scroll-spy 全在 composable 里，本文件只接线——detail.vue 已近 400 行
// 门禁线（scripts/check_vue_size.mjs），不再往里塞监听逻辑。
const {
  items: navItems,
  activeId: navActiveId,
  goTo: goToNavSection
} = useProductPageNav(product, pageMain);

// 市场 / 场所标签已随识别卡移入 ProductIdentityCard（那里自行 ensure）；
// asset_type 标签（页头副标题）用模块级导入的那份（ composable 也返回同一个函数）。
const { ensure: ensureEnums } = useEnumLabels();

onMounted(() => {
  // 市场 / 场所的中文标签来自后端 /api/utils/enums（**无前端镜像**，不像 asset_type
  // 那样有同步回退），必须等拉取完成；marketLabel/venueLabel 读 enums ref，
  // 拉到的瞬间模板自动重渲染。
  void ensureEnums();
});

/** 路径段 → 产品引用；品类段不在一期白名单内时为 null（交 404 态） */
const productRef = computed(() => parseProductRef(router.currentRoute.value));

/** 原始 symbol：仅用于错误提示回显，原样展示不拼不剥 */
const rawSymbol = computed(() => router.currentRoute.value.params.symbol ?? "");

const headerTitle = computed(() => product.value?.display_name || "产品详情");
const headerSubtitle = computed(() =>
  product.value ? assetTypeLabel(product.value.asset_type) : ""
);

/** 产品品类 → 对比篮子品类；不在第一期三品类内的标的（如股票）不渲染对比入口 */
const compareKind = computed<CompareKind | null>(() => {
  const t = product.value?.asset_type;
  return COMPARE_KINDS.find(k => k === t) ?? null;
});

/** 实时估值只对场内品类有意义（场外基金走净值；指数无行情源；基金经理无行情）。
 *  ETF 自 #1974 起与股票同属场内，故一并放行。 */
const showRealtime = computed(() =>
  ["stock", "etf"].includes(product.value?.asset_type ?? "")
);

const {
  enabled: realtimeEnabled,
  status: realtimeStatus,
  lastUpdateTime: realtimeLastUpdate,
  toggle: toggleRealtime
} = useRealtimeQuotes(
  // 骨架期尚无持仓上下文（持仓区块在 #1966 接入），此处返回空集合：
  // 组合式函数仍按平台总闸 / 用户偏好接线，等持仓数据到位后在此传入该产品持仓即可。
  () => [],
  () => undefined
);

async function loadProduct() {
  const ref = productRef.value;
  if (!ref || !isDetailAssetType(ref.assetType)) {
    product.value = null;
    notFound.value = true;
    return;
  }

  loading.value = true;
  notFound.value = false;
  loadError.value = false;
  startSkeleton(); // 阈值（铁律4）：>200ms 才点亮骨架屏，快请求跳过避免闪屏
  try {
    const { data } = await resolveProduct({
      symbol: ref.symbol,
      // 不带 market / venue（#2006）：详情页 URL 不承载消歧参数，从前这里传的
      // 永远是 undefined；消歧由后端按 symbol 判定（取证：库内无同码多实体）。
      // 路径段仅作提示：后端判定优先于此（设计 §3.3「不信任手输路径」）
      asset_type: ref.assetType
    });
    product.value = data;
    recordRecentProduct({
      symbol: data.symbol,
      assetType: data.asset_type,
      name: data.display_name
    });
  } catch (e) {
    // #3857：区分「确实未收录」（404）与「网络/服务异常」（其余）。后者不能
    // 说成「暂未被收录」——那会把一次网络抖动误导成产品下架。
    product.value = null;
    if (errorStatusOf(e) === 404) {
      notFound.value = true;
    } else {
      loadError.value = true;
    }
  } finally {
    settleSkeleton();
    loading.value = false;
  }
}

function goWatchlist() {
  // 自选页路由是 `/watchlist`（router/modules/home.ts）。这里曾写成 `/asset/watchlist`——
  // 那条路径并不存在，会被本页路由 `/:assetType/:symbol` 抢先匹配（assetType="asset"、
  // symbol="watchlist"），于是按钮把用户送回同一个「未找到该产品」空态，还提示
  // 「代码 watchlist 暂未被收录」：自选页面路径被当成产品代码去查了。
  router.push("/watchlist");
}

watch(productRef, loadProduct, { immediate: true });
</script>

<template>
  <div class="product-detail" :style="{ backgroundColor: 'var(--bg-page)' }">
    <PageHeaderBar
      :title="headerTitle"
      :subtitle="headerSubtitle"
      scroll-on-overflow
    >
      <template #action>
        <!-- 「问这个」（2026-12-25 移到页头右上角）：指向页头标题这个标的本身，
             不再贴在经理卡的「基金公司」旁被误读成问公司；所有品类统一入口，
             带上下文直接作答（auto=1 + fast）。 -->
        <ProductAskButton v-if="product" :product="product" />
        <!-- 自选状态的唯一落点（2026-11-26 用户实测：识别卡里那行「已关注」既不能点
             取消、也不说分组标签 ⇒ 改成页头可操作控件）。未登录时 in_watchlist 为
             null，控件自身不渲染。 -->
        <ProductWatchToggle
          v-if="product"
          :symbol="product.symbol"
          :display-name="product.display_name"
          :market="product.market"
          :asset-type="product.asset_type"
          :venue="product.venue"
          :in-watchlist="product.in_watchlist"
        />
        <!-- 提醒入口（#3934）：与自选并列，**设提醒不写自选**。无行情品类
             （指数 / 经理 / 投顾组合）由后端 `has_quote` 判据决定不渲染——
             前端不抄品类清单，那份清单改一次这里就漂一次。 -->
        <ProductAlertButton
          v-if="product"
          :symbol="product.symbol"
          :display-name="product.display_name"
          :market="product.market"
          :asset-type="product.asset_type"
          :venue="product.venue"
        />
        <!-- 对比篮子入口（#1969）：与自选 toggle 同级并列，两者互不写入 -->
        <CompareToggle
          v-if="product && compareKind"
          :kind="compareKind"
          :symbol="product.symbol"
          :name="product.display_name"
        />
        <!-- 页内导航（2026-11 形态变更）：从「顶部胶囊 + 右侧 rail」收到**页头右上角下拉**。
             理由见 components/PageTocMenu 头注释：组合详情页六区块的胶囊会挤成两行，
             而右侧 rail 固定吃掉 160px 内容宽——「方向对照」的五列网格靠宽度才能读。
             状态仍来自同一个 useProductPageNav，形态只是投影。 -->
        <PageTocMenu
          v-if="navItems.length > 1"
          :items="navItems"
          :active-id="navActiveId"
          @navigate="goToNavSection"
        />
        <RealtimeEstimateToggle
          v-if="showRealtime"
          :enabled="realtimeEnabled"
          :status="realtimeStatus"
          :last-update-time="realtimeLastUpdate"
          text="实时估值"
          @toggle="toggleRealtime()"
        />
      </template>
    </PageHeaderBar>

    <!-- 骨架屏：阈值控制（铁律4）在 loadProduct——≤200ms 返回时 showSkeleton 不置位 -->
    <PageSkeleton
      v-if="loading && showSkeleton"
      :cards="2"
      :chart-cols="1"
      :table-rows="4"
    />

    <CardBlock v-else-if="loadError" class="product-detail__empty">
      <ErrorState
        kind="error"
        message="产品信息加载失败"
        hint="可能是网络或服务异常，请重试"
        @retry="loadProduct"
      />
    </CardBlock>

    <CardBlock v-else-if="notFound" class="product-detail__empty">
      <IconifyIconOffline icon="ep:search" class="product-detail__empty-icon" />
      <p class="product-detail__empty-title">未找到该产品</p>
      <p class="product-detail__empty-text">
        代码 {{ rawSymbol }} 暂未被收录，可能已下架或代码有误。
      </p>
      <el-button type="primary" plain @click="goWatchlist">回到自选</el-button>
    </CardBlock>

    <template v-else-if="product">
      <div class="product-detail__body">
        <div ref="pageMain" class="product-detail__main">
          <!-- 正文区块栈：识别卡 → 持仓 → 走势 → 交易 → 各品类区块 → 关联标的 → 外链。
               顺序、门控条件与逐块理由见 components/ProductDetailSections.vue；
               本组件保持多根，因此这些卡仍是 .product-detail__main 的直接子节点。 -->
          <ProductDetailSections :product="product" @changed="loadProduct">
            <template #sections><slot name="sections" /></template>
          </ProductDetailSections>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.product-detail {
  min-height: 100%;
  padding: var(--space-6);
  font-family: var(--font-ui);
  font-variant-numeric: tabular-nums;
}

/* 正文单列（2026-11）：目录 rail 移到页头右上角后不再占宽，
   主列直接吃满内容区；保留这层 flex 是为了 `min-width: 0` 与后续侧栏扩展位。 */
.product-detail__body {
  display: flex;
  gap: var(--space-5);
}

/* 区块纵向节奏：设计笔记（product-detail-page-design-2026-10-08.md §13）写明
   「间距由容器 gap 控制」，但实现漏了这层——实测卡片相贴（相邻 gap 全 0）。
   借页内导航接线一并补上：取 --space-5（20px），与探市页卡片节奏一致；
   本页卡片密度高（一页 9~14 张），不用 --space-section 的 48px。 */
.product-detail__main {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: var(--space-5);
  min-width: 0;
}

.product-detail__empty {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  align-items: center;
  padding: var(--space-12) var(--space-6);
  text-align: center;
}

.product-detail__empty-icon {
  font-size: var(--text-display);
  color: var(--text-tertiary-ink);
}

.product-detail__empty-title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.product-detail__empty-text {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
