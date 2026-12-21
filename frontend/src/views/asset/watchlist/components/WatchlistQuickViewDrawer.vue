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
    :detail-available="detailOpenable"
    :detail-hint="detailOpenable ? '看历史曲线与交易记录' : '该品类暂无详情页'"
    :disclaimer="disclaimer"
    :instant-close="instantClose"
    :switch-index="switchIndex"
    :switch-total="switchTotal"
    @update:model-value="emit('update:modelValue', $event)"
    @detail="goDetail"
    @prev="onSwitch(-1)"
    @next="onSwitch(1)"
  >
    <!-- 头部标签：自管元数据（定投/核心仓…）上提到头部，不再与备注末行的分组/日期同色混排 -->
    <template v-if="tagChips.length" #tags>
      <span
        v-for="chip in tagChips"
        :key="chip.id"
        class="pd-tag"
        :style="{
          backgroundColor: chip.bg,
          borderColor: chip.border
        }"
        >{{ chip.name }}</span
      >
    </template>

    <!-- 锚点：有价格给最新价 + 涨跌幅副行，组合给组合净值；两者都不可得则不传 anchor -->
    <template v-if="anchorKind" #anchor>
      <template v-if="anchorKind === 'price'">
        <!-- 两个裸数字（净值 + 涨跌幅）没有文字说明，读者分不清哪个是净值、哪个是当日涨跌
             （2026-12-21 用户反馈）。两处各挂一行 13px 字段名，数字仍然保持主次。 -->
        <span class="pd-anchor__label">最新价</span>
        <MoneyDisplay
          :value="item?.current_price"
          :precision="precision"
          size="lg"
          :show-sign="false"
          :auto-color="false"
        />
        <div class="pd-anchor__sub">
          <span class="pd-anchor__field">当日涨跌</span>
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
          <span class="pd-anchor__field">组合净值</span>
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

    <!-- 基金经理：档案指标 + 代表作（公司只在「信息」分区出现一次，头部不再重复） -->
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
      :holdings-list="holdingsList"
      :latest-adjust="latestAdjust"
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
import { formatDate } from "@/utils/date";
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
import { hasHolding, kpiOf, partitionsOf } from "./quickView/partitionFacts";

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
const isQieman = computed(() => isQiemanPlatform(props.item?.advisor_platform));
const isManager = computed(() => assetType.value === "manager");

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
const anchorKind = computed<"price" | "nav" | null>(() => {
  if (hasPriceOf(props.item)) return "price";
  if (isPortfolio.value && props.item?.advisor_nav != null) return "nav";
  return null;
});

/**
 * 头部标签 chips：`tag_ids` → 名称 + 颜色（数据色例外：标签色是用户数据，
 * 缺失回退中性 token）。删掉的标签 id 直接跳过，不渲染空 chip。
 */
const tagChips = computed(() =>
  (props.item?.tag_ids ?? []).flatMap(id => {
    const tag = props.allTags?.find(t => t.id === id);
    if (!tag?.name) return [];
    const color = tag.color || "";
    const isHex = color.startsWith("#");
    return [
      {
        id,
        name: tag.name,
        bg: isHex ? `${color}1f` : "var(--bg-soft)",
        border: isHex ? `${color}66` : "var(--border-default)"
      }
    ];
  })
);

/**
 * 免责声明**只在基金类抽屉显示**（fund / money_fund）。
 *
 * 那句「基金有风险，投资需谨慎……」本身是对的、也是合规必需（基金销售/展示的固定表述），
 * 但挂在股票 / ETF / 可转债 / 指数 / 经理 / 投顾组合的抽屉里就答非所问——
 * 用户 2026-12-21 反馈「每一个抽屉里面都显示这条消息，感觉还挺奇怪的」。
 * 判据落在品类：这是「基金风险提示」，不是全站提示。
 */
const disclaimer = computed(() => {
  const t = normalizeAssetType(props.item?.asset_type);
  return t === "fund" || t === "money_fund" ? PRODUCT_DISCLAIMER : null;
});

/** 识别信息行：平台 · 主理人 · 策略（组合）/ 所属公司（经理） */
const metaParts = computed(() =>
  compositeMetaParts(props.item, assetType.value)
);

/** 备注区末行的元信息：缺项整段跳过，用 `·` 连接（不写「—」占位） */
const notesMeta = computed(() => {
  const it = props.item;
  const parts: string[] = [];
  // 「已添加 YYYY-MM-DD」不再写在这里：同一件事已在「持有 · 添加自选日」出现，
  // 抽屉里同一个日期出现两遍（用户 2026-12-21 反馈）；标签已上提到标注区。
  const group = groupNamesText(it?.group_names);
  if (group) parts.push(`所属分组 ${group}`);
  return parts.join(" · ");
});

const { managerLoading, managerProfile } = useQuickViewManager({
  open: () => props.modelValue,
  symbol: () => props.item?.symbol ?? undefined,
  isManager: () => isManager.value
});

const {
  detailLoading,
  detailError,
  holdingsCount,
  missingCount,
  holdingsList,
  latestAdjust
} = useQuickViewDetail({
  open: () => props.modelValue,
  symbol: () => props.item?.symbol ?? undefined,
  isPortfolio: () => isPortfolio.value
});
</script>
