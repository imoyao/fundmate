<script setup lang="ts">
import { computed, ref, watch } from "vue";
import RiseFallText from "@/components/RiseFallText/index.vue";
import type { ProductResolveResult } from "@/api/products";
import {
  fetchFundProfile,
  fetchIndexReturnsCached,
  fetchStockProfile
} from "../productProfileCache";
import {
  fundHeroQuote,
  indexHeroQuote,
  stockHeroQuote,
  type HeroQuote
} from "./productHeroModel";

/**
 * 详情页首屏「第一数字」锚点（#1734 · 设计 §5 识别卡 / 数字三档 hero 24 · strong 18 · label 12）。
 *
 * ## 为什么放在识别卡里
 *
 * 现状：识别卡只有「代码 / 市场 / 场所 / 持仓」四格 14px 小字，用户最关心的
 * 「现在多少钱、今天涨跌」藏在第二屏的资料卡里——六张卡权重均等，首屏没有视觉锚点。
 * 本组件把那一个数字提到识别卡：主数字 24px、日涨跌 18px、标签与日期 12px。
 *
 * ## 口径
 *
 * - 取数与口径全在 `productHeroModel`（纯函数，含单测）；本组件只负责取数与渲染；
 * - **与下方区块共用同一次请求**（`productProfileCache`）：基金资料 / 股票行情 /
 *   阶段性收益三块本来就要取同一份，不因首屏多一块而多发请求；
 * - 主数字拿不到就**整块不渲染**（`quote === null`）：不摆一个「—」的大号数字占位；
 * - 竞态：快速切品类 / 换代码时只认最后一次请求（`seq`）。
 */
const props = defineProps<{ product: ProductResolveResult }>();

const quote = ref<HeroQuote | null>(null);
let seq = 0;

function reset() {
  quote.value = null;
}

async function load() {
  const p = props.product;
  const assetType = (p.asset_type || "").trim().toLowerCase();
  const token = ++seq;
  if (!p.symbol) {
    reset();
    return;
  }
  try {
    let next: HeroQuote | null = null;
    if (assetType === "fund") {
      next = fundHeroQuote(await fetchFundProfile(p.symbol));
    } else if (assetType === "stock" || assetType === "etf") {
      next = stockHeroQuote(
        await fetchStockProfile(p.symbol, p.market),
        assetType
      );
    } else if (assetType === "index") {
      next = indexHeroQuote(await fetchIndexReturnsCached(p.symbol));
    }
    if (token === seq) quote.value = next;
  } catch {
    // 未收录 / 网络异常：锚点不渲染，不影响识别卡其余事实项（各区块自行降级）
    if (token === seq) reset();
  }
}

watch(
  () => [props.product.symbol, props.product.asset_type, props.product.market],
  load,
  { immediate: true }
);

/** 主数字拿不到时整块不渲染（不是空壳） */
const visible = computed(() => quote.value !== null);
</script>

<template>
  <div v-if="visible && quote" class="hero-quote">
    <p class="hero-quote__label">{{ quote.label }}</p>
    <p class="hero-quote__value" :class="quote.valueClass">
      {{ quote.value }}
    </p>
    <p class="hero-quote__delta" :class="quote.valueClass">
      <RiseFallText
        v-if="quote.deltaPct != null"
        :value="quote.deltaPct"
        size="strong"
      />
      <span v-else class="hero-quote__nodata">—</span>
      <span v-if="quote.deltaAmount" class="hero-quote__amount">
        {{ quote.deltaAmount }}
      </span>
    </p>
    <p v-if="quote.note" class="hero-quote__date">{{ quote.note }}</p>
  </div>
</template>

<style scoped>
.hero-quote {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.hero-quote__label {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 主数字：design.md 数字三档的 hero 档（24px / 600），等宽 + tabular-nums */
.hero-quote__value {
  margin: 0;
  font-family: var(--font-number, monospace);
  font-size: var(--text-num-hero);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
  color: var(--text-primary);
}

.hero-quote__value.is-rise,
.hero-quote__delta.is-rise {
  color: var(--color-rise-ink);
}

.hero-quote__value.is-fall,
.hero-quote__delta.is-fall {
  color: var(--color-fall-ink);
}

/* 日涨跌额（仅场内）：跟在涨跌幅后面，退一档字号 */
.hero-quote__amount {
  font-family: var(--font-number, monospace);
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
}

.hero-quote__delta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
  margin: 0;
}

.hero-quote__nodata {
  font-size: var(--text-num-strong);
  color: var(--text-secondary);
}

.hero-quote__date {
  margin: 0;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}
</style>
