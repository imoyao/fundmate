<!--
  ProductIdentityCard · 详情页首屏「概览卡」（2027-01 首屏重构）

  取代旧识别卡：旧卡只摆「代码 / 场所 / 持仓 / 市场」四格灰字 + 右侧净值列，
  左侧悬空、红色诊断框抢戏（用户三轮反馈）。新卡按「结论先行」重排：

    指标带（净值 / 日涨跌 / 阶段收益）→ 事实网格（档案事实，无底色块）
      → 附注行（基金公司 / 业绩基准）→ 诊断条（一句话结论 + 文字链）

  - 名称 / 代码 / 类型 / 持有状态归页头副标题（`ProductHeaderSubtitle.vue`）：
    卡内不复述产品名与代码；旧 e2e 的「名称只出现一次」不变式继续成立；
  - 基金事实来自 `fund-profile`、阶段收益与诊断结论来自 `fund-performance`
    （均走 `productProfileCache`，与下方区块共用同一次请求）；
  - 股票 / ETF 走行情口径；指数走点位口径；可转债只有市场 / 场所事实。
  - 取数见 `composables/useProductOverview.ts`，展示模型（纯函数 + 单测）见
    `productOverviewModel.ts`。
-->
<script setup lang="ts">
import { computed, onMounted, useSlots } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import { useEnumLabels } from "@/composables/useEnumLabels";
import type { ProductResolveResult } from "@/api/products";
import { useProductOverview } from "../composables/useProductOverview";
import {
  OVERVIEW_ASSET_TYPES,
  buildFundDiagnosis,
  buildFundFacts,
  buildFundMeta,
  buildFundMetrics,
  buildIndexMetrics,
  buildMarketFacts,
  buildStockMetrics
} from "./productOverviewModel";
import OverviewMetricBand from "./overviewSection/OverviewMetricBand.vue";
import OverviewFactsGrid from "./overviewSection/OverviewFactsGrid.vue";
import OverviewDiagnosisStrip from "./overviewSection/OverviewDiagnosisStrip.vue";

const props = defineProps<{
  product: ProductResolveResult;
}>();

const slots = useSlots();
const { ensure: ensureEnums, marketLabel, venueLabel } = useEnumLabels();
onMounted(() => {
  // 市场 / 场所中文标签来自后端 /enums（无前端镜像），拉到的瞬间模板自动重渲染
  void ensureEnums();
});

const assetType = computed(() =>
  (props.product.asset_type || "").trim().toLowerCase()
);
const isFund = computed(() => assetType.value === "fund");
const showOverview = computed(() =>
  (OVERVIEW_ASSET_TYPES as readonly string[]).includes(assetType.value)
);

const {
  profile,
  performance,
  stockProfile,
  indexReturns,
  pending,
  preparingTimedOut
} = useProductOverview(() => props.product);

const metrics = computed(() => {
  if (isFund.value) return buildFundMetrics(profile.value, performance.value);
  if (assetType.value === "stock" || assetType.value === "etf") {
    return buildStockMetrics(stockProfile.value, assetType.value);
  }
  if (assetType.value === "index") return buildIndexMetrics(indexReturns.value);
  return [];
});

const facts = computed(() => {
  if (isFund.value) return buildFundFacts(profile.value);
  return buildMarketFacts(
    props.product,
    marketLabel(props.product.market),
    venueLabel(props.product.venue)
  );
});

const meta = computed(() => (isFund.value ? buildFundMeta(profile.value) : []));

const diagnosis = computed(() =>
  isFund.value ? buildFundDiagnosis(performance.value) : null
);

/** 冷基金首访净值回补在途：指标带整体为空时由指标带渲染骨架（#4313） */
const showPending = computed(
  () => isFund.value && pending.value && metrics.value.length === 0
);

const visible = computed(
  () =>
    showOverview.value &&
    (metrics.value.length > 0 ||
      showPending.value ||
      facts.value.length > 0 ||
      meta.value.length > 0 ||
      diagnosis.value !== null ||
      Boolean(slots.marketContext))
);
</script>

<template>
  <CardBlock v-if="visible" class="product-detail__overview">
    <OverviewMetricBand
      v-if="metrics.length || showPending"
      :metrics="metrics"
      :pending="showPending"
      :preparing-timed-out="preparingTimedOut"
    />

    <OverviewFactsGrid :facts="facts" :meta="meta">
      <template v-if="$slots.marketContext" #marketContext>
        <slot name="marketContext" />
      </template>
    </OverviewFactsGrid>

    <OverviewDiagnosisStrip
      v-if="diagnosis"
      :conclusion="diagnosis.conclusion"
    />
  </CardBlock>
</template>

<style scoped>
/* 概览卡用整幅指标带 / 诊断条铺满卡片：清掉 CardBlock 的统一内边距，
   各区自己给左右 24（窄屏 16）。选择器写两遍是为了压过 CardBlock 的
   scoped `.card-block { padding }`（同特异性时取决于样式注入顺序）。 */
.product-detail__overview.product-detail__overview {
  padding: 0;
  overflow: hidden;
}
</style>
