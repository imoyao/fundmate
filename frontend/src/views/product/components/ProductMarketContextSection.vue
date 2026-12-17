<!--
  ProductMarketContextSection · 详情页申万一级行业背景 × 行业拥挤度（形态二）。

  两种形态共用 useMarketContext 取数：
  - compact（股票/ETF）：嵌在顶部识别卡里的**一个指标**——单行业名 + 拥挤度数字。
    股票只有一个申万一级归属，不值得独占整行卡片（用户 2026-12-16 拍板）。
  - 完整卡（基金 / 指数）：多行业分布 + 拥挤度条 + 一步下钻探市行业情绪。
    基金走 fund_holdings 穿透、指数走成分股聚合，均按裸六位申万码与拥挤度对齐。

  取数两路 Promise.allSettled 互不阻塞；拥挤度口径（综合 / 成交额分位）由
  marketContextModel 随数值下发，脚注标出当前口径；无归属 / 无拥挤度诚实显「—」。
-->
<script setup lang="ts">
import { computed } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { useMarketContext } from "@/composables/useMarketContext";
import { crowdingBarStyle } from "@/utils/temperatureFormat";

defineOptions({ name: "ProductMarketContextSection" });

const props = defineProps<{
  symbol: string;
  assetType: string;
  /** 紧凑形态：股票/ETF 嵌在识别卡里，只显示一个行业 + 一个数字 */
  compact?: boolean;
}>();

const DASH = "—";
const { loading, failed, rows, primary, crowdingDate } = useMarketContext(
  () => props.symbol,
  () => props.assetType
);

/** 基金/指数才有多行业占比列；股票单行业恒 100%，不显示 */
const showShare = computed(
  () => props.assetType === "index" || props.assetType === "fund"
);
const shareLabel = computed(() =>
  props.assetType === "fund" ? "占净值" : "成分"
);
const exploreQuery = { view: "detail", focus: "emotion" };
</script>

<template>
  <!-- 紧凑形态：识别卡里的一个指标行，无独立卡壳 -->
  <div v-if="compact" class="market-fact">
    <span class="market-fact__label">申万行业</span>
    <template v-if="primary">
      <span class="market-fact__name">{{ primary.industry_name }}</span>
      <span class="market-fact__value" :class="primary.crowdingClass">
        {{
          primary.crowding_pct == null
            ? DASH
            : `${primary.crowding_pct.toFixed(1)}%`
        }}
      </span>
      <RouterLink
        class="market-fact__link"
        :to="{ path: '/explore', query: exploreQuery }"
      >
        探市 →
      </RouterLink>
    </template>
    <span v-else class="market-fact__name">{{
      loading ? "读取中…" : DASH
    }}</span>
  </div>

  <!-- 完整卡：基金 / 指数的多行业分布 -->
  <CardBlock v-else class="market-context-section">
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
    <p v-else-if="!rows.length" class="market-context-section__hint">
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
          <span v-if="showShare" class="market-context-section__share">
            {{ shareLabel }}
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
            >滞后</span
          >
        </li>
      </ul>
      <p class="market-context-section__foot">
        {{ rows[0]?.crowdingBasis || "拥挤度" }}分位 · 更新：{{
          crowdingDate || "暂无"
        }}
      </p>
    </template>
  </CardBlock>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.market-fact {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;

  &__label {
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
  }

  &__name {
    font-size: var(--text-small);
    color: var(--text-primary);
  }

  &__value {
    font-size: var(--text-num-strong);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);

    &.val-low {
      color: var(--temp-low-ink, var(--temp-low));
    }

    &.val-mid {
      color: var(--text-primary);
    }

    &.val-high {
      color: var(--temp-high-ink, var(--temp-high));
    }
  }

  &__link {
    font-size: var(--text-label);
    color: var(--brand-ink);
    text-decoration: none;

    &:hover {
      text-decoration: underline;
    }
  }
}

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

    &.val-low {
      color: var(--temp-low-ink, var(--temp-low));
    }

    &.val-high {
      color: var(--temp-high-ink, var(--temp-high));
    }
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

    &.val-low {
      background: var(--temp-low);
    }

    &.val-mid {
      background: var(--temp-mid);
    }

    &.val-high {
      background: var(--temp-high);
    }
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
