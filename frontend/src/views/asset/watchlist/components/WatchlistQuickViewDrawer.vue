<!--
  WatchlistQuickViewDrawer · 自选行「速览」抽屉（#1285）

  两级模型的第一步：行点击 → 抽屉（速览）→ footer「查看详情」→ 完整详情页。
  骨架、两条线、宽度与出口位置一律由 `ProductDrawer` 承担（设计
  `docs/design/product-detail-drawer.md`），本文件只决定「里面放什么」。

  内容顺序（§6）：锚点（最新价 / 组合净值）→ ①持有 → ②投顾信息 → ③成分与调仓 → ④备注。
  原先独立的「行情」区块并进锚点（同一个问题不答两遍），「信息」区块（添加自选日 /
  分组 / 标签）降为备注区末行 13px 元信息——标签与分组是管理元数据，不是决策信息。

  各区块在 `quickView/`，纯函数在 `quickView/quickViewModel.ts`，按需拉取在
  `quickView/useQuickViewDetail.ts`。
-->
<template>
  <ProductDrawer
    :model-value="modelValue"
    :name="item?.display_name || item?.symbol"
    :symbol="item?.symbol"
    :asset-type="item?.asset_type"
    :type-label="item?.type_label"
    :meta="metaParts"
    :tags="headerTags"
    :detail-available="detailOpenable"
    :detail-hint="detailOpenable ? '看历史曲线与交易记录' : '该品类暂无详情页'"
    :disclaimer="showDisclaimer ? PRODUCT_DISCLAIMER : null"
    :instant-close="instantClose"
    :switch-index="switchIndex"
    :switch-total="switchTotal"
    @update:model-value="emit('update:modelValue', $event)"
    @detail="goDetail"
    @prev="onSwitch(-1)"
    @next="onSwitch(1)"
  >
    <!-- 锚点：场外基金给「当前净值 + 当日涨跌幅」带标签；场内给最新价 + 涨跌幅；组合给组合净值 -->
    <template v-if="anchorKind" #anchor>
      <template v-if="anchorKind === 'nav' && navAnchor">
        <div class="pd-anchor__labeled">
          <span class="pd-anchor__label">{{ navAnchor.navLabel }}</span>
          <MoneyDisplay
            :value="navAnchor.nav"
            size="lg"
            :precision="4"
            :show-sign="false"
            :show-currency="false"
            :auto-color="false"
          />
        </div>
        <div class="pd-anchor__sub">
          <span class="pd-anchor__label">当日涨跌幅</span>
          <RiseFallText
            v-if="navAnchor.changePct != null"
            :value="navAnchor.changePct"
            size="sm"
          />
          <span v-else>暂无涨跌数据</span>
          <span v-if="navAnchor.navDate">· 截至 {{ navAnchor.navDate }}</span>
        </div>
      </template>
      <template v-else-if="anchorKind === 'price'">
        <MoneyDisplay
          :value="item?.current_price"
          :precision="precision"
          size="lg"
          :show-sign="false"
          :auto-color="false"
        />
        <div class="pd-anchor__sub">
          <RiseFallText
            v-if="hasChange"
            :value="item?.change_pct as number"
            size="sm"
          />
          <span v-else>暂无涨跌数据</span>
        </div>
      </template>
      <template v-else>
        <MoneyDisplay
          :value="item?.advisor_nav"
          size="lg"
          :precision="4"
          :show-sign="false"
          :show-currency="false"
          :auto-color="false"
        />
        <div class="pd-anchor__sub">
          <span>组合净值</span>
          <span v-if="item?.advisor_nav_date"
            >截至 {{ item?.advisor_nav_date }}</span
          >
        </div>
      </template>
    </template>

    <QuickViewHoldingSection
      v-if="isHoldable && holding"
      :item="item"
      :precision="precision"
    />

    <!-- 无持仓品类（指数 / 组合 / 未持仓可转债）的关键数，数字层级第二档 -->
    <QuickViewKpi v-if="kpi" :title="kpi.title" :items="kpi.items" />

    <!-- 品类信息矩阵：字段缺失的整块不渲染 -->
    <QuickViewPartitionSection
      v-for="partition in partitions"
      :key="partition.title"
      :partition="partition"
    />

    <!-- P6-3 #4196：持有人与利益事实（仅基金行 evidence 有值时渲染） -->
    <QuickViewEvidenceSection v-if="item" :item="item" />

    <QuickViewManagerSection
      v-if="isManager"
      :loading="managerLoading"
      :profile="managerProfile"
    />

    <QuickViewAdvisorSection v-if="isPortfolio" :item="item" />

    <QuickViewAdjustSection
      v-if="isPortfolio"
      :loading="detailLoading"
      :error="detailError"
      :holdings-count="holdingsCount"
      :missing-count="missingCount"
      :holdings="advisorHoldings"
      :adjust-groups="adjustGroups"
      :is-qieman="isQieman"
    />

    <!-- 提醒放在备注之前：它是可执行项，备注是查阅项 -->
    <QuickViewAlertSection :item="item" :auto-expand="autoExpandAlert" />

    <QuickViewNotesSection
      :item="item"
      :meta-text="notesMeta"
      @edit-notes="emit('edit-notes', $event)"
    />
  </ProductDrawer>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import type { WatchlistItem } from "@/api/watchlist";
import type { useWatchlistValuation } from "@/views/asset/watchlist/composables/useWatchlistValuation";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import RiseFallText from "@/components/RiseFallText/index.vue";
import ProductDrawer from "@/components/ProductDrawer/index.vue";
import { PRODUCT_DISCLAIMER } from "@/components/ProductDrawer/disclaimer";
import { pricePrecision } from "@/utils/pricePrecision";
import { resolveDetailPath } from "@/utils/productDetailNav";
import { isDetailAssetType } from "@/utils/productIdentity";
import {
  compositeMetaParts,
  groupNamesText,
  hasChangeOf,
  hasPriceOf,
  isHoldableType,
  isPortfolioType,
  isQiemanPlatform,
  normalizeAssetType
} from "./quickView/quickViewModel";
import { useQuickViewDetail } from "./quickView/useQuickViewDetail";
import { useQuickViewManager } from "./quickView/useQuickViewManager";
import QuickViewHoldingSection from "./quickView/QuickViewHoldingSection.vue";
import QuickViewAdvisorSection from "./quickView/QuickViewAdvisorSection.vue";
import QuickViewManagerSection from "./quickView/QuickViewManagerSection.vue";
import QuickViewAdjustSection from "./quickView/QuickViewAdjustSection.vue";
import QuickViewAlertSection from "./quickView/QuickViewAlertSection.vue";
import QuickViewNotesSection from "./quickView/QuickViewNotesSection.vue";
import QuickViewKpi from "./quickView/QuickViewKpi.vue";
import QuickViewPartitionSection from "./quickView/QuickViewPartitionSection.vue";
import QuickViewEvidenceSection from "./quickView/QuickViewEvidenceSection.vue";
import { hasHolding, kpiOf, partitionsOf } from "./quickView/partitionFacts";
import { navAnchorOf } from "./quickView/navAnchor";

const props = defineProps<{
  modelValue: boolean;
  item: WatchlistItem | null;
  /** 全部标签（用于 tag_ids → 名称映射，与表格渲染同一份数据） */
  allTags?: { id: number; name: string; color?: string | null }[];
  /** 当前筛选结果，供头部切换器连续扫读；不传则隐藏切换器 */
  items?: WatchlistItem[];
  /** 实时估值引擎：今日估算只走它的 todayEstimateOf，不在抽屉里重算 */
  valuation?: ReturnType<typeof useWatchlistValuation>;
  /** 由操作列「设置提醒」入口打开时为 true：直接展开提醒表单 */
  autoExpandAlert?: boolean;
}>();

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
  /** 点击「编辑」→ 由页面打开备注编辑弹窗（复用 #1285 的 NotesEditorDialog） */
  "edit-notes": [item: WatchlistItem];
  /** 头部切换器：换标的但不关闭抽屉 */
  "switch-item": [item: WatchlistItem];
}>();

const router = useRouter();

/** 头部切换器：按当前筛选结果定位，虚拟行 / 不在列表里的标的隐藏切换器 */
const switchIndex = computed(() => {
  if (!props.items?.length || !props.item) return 0;
  const index = props.items.findIndex(row => row.id === props.item?.id);
  return index < 0 ? 0 : index + 1;
});
const switchTotal = computed(() => props.items?.length ?? 0);

function onSwitch(offset: -1 | 1) {
  const target = props.items?.[switchIndex.value - 1 + offset];
  if (target) emit("switch-item", target);
}

/** 有详情页的品类由 `productIdentity` 白名单单点判定（设计 §3.1） */
const detailOpenable = computed(() =>
  isDetailAssetType(props.item?.asset_type)
);

/**
 * 本次关闭不播收起动画（跳详情页专用）。
 *
 * 关闭动画 0.3s 与路由 fade-transform 0.5s 会交叠成两段抢帧的动画（见
 * `_pd.scss` 末尾）；跳转这一路把收起动画按 0 处理，视觉上只剩一次页面切换。
 * 每次重新打开都复位，否则上一次跳转会把后续 ESC / 点遮罩的正常关闭也变成瞬时。
 */
const instantClose = ref(false);
watch(
  () => props.modelValue,
  visible => {
    if (visible) instantClose.value = false;
  }
);

async function goDetail() {
  const it = props.item;
  if (!it) return;
  try {
    // 字段齐全时内部直接拼路径；缺失则回后端问权威品类（前端不推断）
    const path = await resolveDetailPath({
      symbol: it.symbol,
      assetType: it.asset_type,
      market: it.market,
      venue: it.venue
    });
    if (!path) {
      ElMessage.warning("该品类详情页暂未开放");
      return;
    }
    // 先关抽屉再跳：否则抽屉会盖住刚打开的详情页
    instantClose.value = true;
    emit("update:modelValue", false);
    await router.push(path);
  } catch {
    ElMessage.warning("未找到该产品，可能已下架或代码有误");
  }
}

const assetType = computed(() => normalizeAssetType(props.item?.asset_type));
const isHoldable = computed(() => isHoldableType(assetType.value));
const isPortfolio = computed(() => isPortfolioType(assetType.value));
const isManager = computed(() => assetType.value === "manager");
const isQieman = computed(() => isQiemanPlatform(props.item?.advisor_platform));

/**
 * 免责声明只对「基金有风险」真正成立的品类显示（#1864）：
 * 场外/场内基金、投顾组合、持仓类标的；指数、基金经理这类非基金实体不重复这条文案。
 * 文案本身仍取唯一常量 PRODUCT_DISCLAIMER，不做第二份改写。
 */
const showDisclaimer = computed(() => {
  const type = assetType.value;
  return (
    type === "fund" ||
    type === "money_fund" ||
    type === "etf" ||
    type === "portfolio"
  );
});

/** 数字层级第二档与品类分区：无持仓的品类由 kpiOf 提供该品类关键数 */
const holding = computed(() => hasHolding(props.item));
const kpi = computed(() => kpiOf(props.item));
const todayEstimate = computed(() => {
  const it = props.item;
  if (!it || !props.valuation) return null;
  return props.valuation.todayEstimateOf(it);
});
const partitions = computed(() =>
  partitionsOf(props.item, { todayEstimate: todayEstimate.value })
);

const precision = computed(() => pricePrecision(props.item?.asset_type ?? ""));

const hasChange = computed(() => hasChangeOf(props.item));

/**
 * 锚点取值：有价格 → 最新价；组合 → 组合净值；都没有 → 不渲染锚点（§4 每抽屉恰好一个）。
 *
 * 价格这一档**按数据可得判定**而不是按「可持有品类」：原「行情」区块对所有品类都展示
 * 最新价，并进锚点后若只对可持有品类开放，指数 / 可转债行会凭空丢掉主数值。
 */
const navAnchor = computed(() => navAnchorOf(props.item));

const anchorKind = computed<"price" | "nav" | null>(() => {
  // 场外基金优先走带标签的净值锚点（#1864）
  if (navAnchor.value) return "nav";
  if (hasPriceOf(props.item)) return "price";
  if (isPortfolio.value && props.item?.advisor_nav != null) return "nav";
  return null;
});

/** 识别信息行：平台 · 主理人 · 策略（组合）/ 所属公司（经理） */
const metaParts = computed(() =>
  compositeMetaParts(props.item, assetType.value)
);

/**
 * 头部标签胶囊（#1864）：标签从底部元信息挪到品类胶囊旁，用各自颜色区分。
 * 分组也是管理元数据，但不属于「标签」语义，仍留在备注元信息里。
 */
const headerTags = computed(() => {
  const ids = props.item?.tag_ids ?? [];
  return ids
    .map(id => props.allTags?.find(t => t.id === id))
    .filter(
      (t): t is { id: number; name: string; color?: string | null } => !!t
    );
});

/** 备注区末行的元信息：标签已上移、添加日与「持有·添加自选日」重复，都不再写（#1864） */
const notesMeta = computed(() => {
  const it = props.item;
  const parts: string[] = [];
  const group = groupNamesText(it?.group_names);
  if (group) parts.push(`所属分组 ${group}`);
  return parts.join(" · ");
});

const {
  detailLoading,
  detailError,
  holdingsCount,
  missingCount,
  holdings: advisorHoldings,
  adjustGroups
} = useQuickViewDetail({
  open: () => props.modelValue,
  symbol: () => props.item?.symbol ?? undefined,
  isPortfolio: () => isPortfolio.value
});

const { loading: managerLoading, profile: managerProfile } =
  useQuickViewManager({
    open: () => props.modelValue,
    symbol: () => props.item?.symbol ?? undefined,
    isManager: () => isManager.value
  });
</script>
