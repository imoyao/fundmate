<!--
  ProductMarketContextSection · 详情页「市场背景」卡（形态二 · 场景融合）

  回答一个问题：这只标的所在的申万一级行业，现在有多拥挤？数据分两路取：
  - 行业归属：GET /api/products/industry-profile/（股票/ETF 直查 sw1，指数按成分股聚合）；
  - 行业拥挤度：复用探市既有 GET /api/temperature/multi?source=industry_crowding，
    按 **item_code === industry_code** 精确对齐（两者都是裸六位申万码）。

  取数纪律：两路 Promise.allSettled 互不阻塞——归属取不到仍显示行业分布的空态，
  拥挤度取不到仍显示行业名与占比，任一失败都不让对方消失，也绝不显示 0。

  下钻：卡片右上角走与自选页市场锚点卡同款的探市深链契约
  （view=detail + focus=emotion，见 explore/exploreView/usePanelSwitch.ts），
  一点直达深度档的行业情绪区块，而不是甩到探市首页。

  口径诚实：指数给的是「成分股的申万归属分布」（按只数），不是指数官方行业权重，
  脚注原样透出后端 note；拥挤度分位若综合口径未积累满则降级成交额占比分位，
  并在脚注标明当前口径名（见 marketContextModel.ts）。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { getIndustryProfile, type IndustryProfile } from "@/api/products";
import { getMultiItems } from "@/api/temperature";
import { crowdingBarStyle } from "@/utils/temperatureFormat";
import {
  buildMarketContextRows,
  type CrowdingItemLike
} from "./marketContextModel";

defineOptions({ name: "ProductMarketContextSection" });

const props = defineProps<{
  symbol: string;
  assetType: string;
}>();

const DASH = "—";

const loading = ref(false);
const failed = ref(false);
const profile = ref<IndustryProfile | null>(null);
const crowdingItems = ref<CrowdingItemLike[]>([]);
const crowdingDate = ref("");

const rows = computed(() =>
  buildMarketContextRows(profile.value, crowdingItems.value)
);
const isIndex = computed(() => props.assetType === "index");

/** 与自选页 WatchlistMarketBridge 同款的探市区块深链 */
const exploreQuery = { view: "detail", focus: "emotion" };

async function load() {
  if (!props.symbol) return;
  loading.value = true;
  failed.value = false;
  profile.value = null;
  crowdingItems.value = [];
  crowdingDate.value = "";
  try {
    const [profileResult, crowdingResult] = await Promise.allSettled([
      getIndustryProfile({ symbol: props.symbol, asset_type: props.assetType }),
      getMultiItems("industry_crowding")
    ]);
    if (profileResult.status === "fulfilled") {
      profile.value = profileResult.value.data ?? null;
    } else {
      failed.value = true;
    }
    if (crowdingResult.status === "fulfilled") {
      crowdingItems.value = (crowdingResult.value.data?.items ??
        []) as CrowdingItemLike[];
      crowdingDate.value = crowdingResult.value.data?.date || "";
    }
  } finally {
    loading.value = false;
  }
}

watch(() => [props.symbol, props.assetType], load, { immediate: true });
</script>

<template>
  <CardBlock class="market-context-section">
    <SectionHeader title="市场背景">
      <template #action>
        <RouterLink
          class="market-context-section__link"
          :to="{ path: '/explore', query: exploreQuery }"
        >
          去探市看行业情绪 →
        </RouterLink>
      </template>
    </SectionHeader>

    <p v-if="loading" class="market-context-section__hint">正在读取行业背景…</p>

    <p v-else-if="failed" class="market-context-section__hint">
      {{ DASH }}
      <span class="market-context-section__note"
        >行业归属暂不可用，可到探市直接看行业情绪</span
      >
    </p>

    <p v-else-if="!profile" class="market-context-section__hint">
      {{ DASH }}
      <span class="market-context-section__note">
        该标的暂无申万一级行业归属，无法与行业拥挤度对齐（不代表没有行业风险）
      </span>
    </p>

    <template v-else>
      <ul class="market-context-section__rows">
        <li
          v-for="row in rows"
          :key="row.industry_code"
          class="market-context-section__row"
        >
          <span class="market-context-section__name">{{
            row.industry_name
          }}</span>
          <span v-if="isIndex" class="market-context-section__share">
            成分
            {{ row.share_pct == null ? DASH : `${row.share_pct.toFixed(1)}%` }}
          </span>
          <span
            class="market-context-section__value"
            :class="row.crowdingClass"
          >
            {{
              row.crowding_pct == null
                ? DASH
                : `${row.crowding_pct.toFixed(1)}%`
            }}
          </span>
          <div class="market-context-section__bar">
            <div
              class="market-context-section__fill"
              :class="row.crowdingClass"
              :style="crowdingBarStyle(row.crowding_pct)"
            />
          </div>
          <span
            v-if="row.stale"
            class="market-context-section__stale"
            title="数据暂未更新"
          >
            滞后
          </span>
        </li>
      </ul>
      <p class="market-context-section__foot">
        {{ rows[0]?.crowdingBasis || "拥挤度" }}分位 · 更新：{{
          crowdingDate || "暂无"
        }}
        <template v-if="isIndex && profile.note">；{{ profile.note }}</template>
      </p>
    </template>
  </CardBlock>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.market-context-section {
  &__link {
    font-size: var(--text-small);
    color: var(--brand-ink);
    text-decoration: none;

    &:hover {
      text-decoration: underline;
    }
  }

  &__hint {
    margin: 0;
    font-size: var(--text-small);
    color: var(--text-secondary);
  }

  &__note {
    margin-left: var(--space-2);
    font-size: var(--text-label);
  }

  &__rows {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding: 0;
    margin: 0;
    list-style: none;
  }

  &__row {
    display: grid;
    grid-template-columns: minmax(72px, 1fr) auto auto minmax(60px, 96px) auto;
    gap: var(--space-3);
    align-items: center;

    @include bp.below("md") {
      grid-template-columns: minmax(72px, 1fr) auto auto;
    }
  }

  &__name {
    font-size: var(--text-small);
    color: var(--text-primary);
  }

  &__share,
  &__value {
    font-variant-numeric: tabular-nums;
    text-align: right;
  }

  &__share {
    font-size: var(--text-label);
    color: var(--text-secondary);
  }

  &__value {
    min-width: 56px;
    font-size: var(--text-num-strong);
    font-weight: 600;
    color: var(--text-primary);
  }

  &__bar {
    height: 8px;
    overflow: hidden;
    background: var(--border-default);
    border-radius: 4px;

    @include bp.below("md") {
      display: none;
    }
  }

  &__fill {
    height: 100%;
    border-radius: 4px;
    transition: width 0.4s ease;
  }

  &__fill.val-low {
    background: var(--temp-low);
  }

  &__fill.val-mid {
    background: var(--temp-mid);
  }

  &__fill.val-high {
    background: var(--temp-high);
  }

  &__stale {
    font-size: var(--text-label);
    color: var(--text-secondary);
  }

  &__foot {
    margin: var(--space-3) 0 0;
    font-size: var(--text-label);
    color: var(--text-secondary);
  }
}
</style>
