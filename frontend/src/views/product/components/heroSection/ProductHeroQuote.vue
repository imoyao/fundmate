<script setup lang="ts">
import { computed, ref, watch } from "vue";
import RiseFallText from "@/components/RiseFallText/index.vue";
import type { ProductResolveResult } from "@/api/products";
import {
  fetchFundProfile,
  fetchFundProfileFresh,
  fetchIndexReturnsCached,
  fetchStockProfile
} from "../productProfileCache";
import { useSectionPending } from "../../composables/useSectionPending";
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
    let fundNavPending = false;
    if (assetType === "fund") {
      const profile = await fetchFundProfile(p.symbol);
      // #4313：冷基金首访净值回补在途 → hero 骨架占位 + 局部轮询，出数自动展示
      fundNavPending = !!profile.nav_pending;
      next = fundHeroQuote(profile);
    } else if (assetType === "stock" || assetType === "etf") {
      next = stockHeroQuote(
        await fetchStockProfile(p.symbol, p.market),
        assetType
      );
    } else if (assetType === "index") {
      next = indexHeroQuote(await fetchIndexReturnsCached(p.symbol));
    }
    if (token === seq) {
      quote.value = next;
      syncPending(fundNavPending);
    }
  } catch {
    // 未收录 / 网络异常：锚点不渲染，不影响识别卡其余事实项（各区块自行降级）
    if (token === seq) {
      reset();
      syncPending(false);
    }
  }
}

/**
 * 「准备中」静默重拉（轮询专用，#4313）：绕过缓存取最新净值；失败维持上一
 * pending 状态（一次网络抖动不该掐断轮询，封顶/清空由 composable 负责）。
 * seq 与 load 同源：轮询回来前用户换了标的 → 结果作废。
 */
async function silentRefetch(): Promise<boolean> {
  const token = ++seq;
  try {
    const profile = await fetchFundProfileFresh(props.product.symbol);
    if (token === seq) quote.value = fundHeroQuote(profile);
    return !!profile.nav_pending;
  } catch {
    return pending.value;
  }
}

const {
  pending,
  preparingTimedOut,
  sync: syncPending
} = useSectionPending(silentRefetch);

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

  <!-- #4313：冷基金首访净值回补在途 → 骨架占位（8s 超时换提示语，轮询继续）。
       旧后端无 nav_pending → pending 恒 false → 整块不渲染（原行为不变）。 -->
  <div v-else-if="pending" class="hero-quote" aria-label="净值数据准备中">
    <template v-if="!preparingTimedOut">
      <span class="hero-quote__skeleton hero-quote__skeleton--value" />
      <span class="hero-quote__skeleton hero-quote__skeleton--note" />
    </template>
    <p v-else class="hero-quote__preparing">净值数据准备中，稍后自动出现…</p>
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

/* 「准备中」骨架（#4313）：主数字 + 日期两条呼吸条，8s 超时由模板换成提示语。
   令牌已核（colors.css:310/472，dark.scss:197 有同键覆盖）。 */
.hero-quote__skeleton {
  display: block;
  background-color: var(--bg-soft);
  border-radius: var(--radius-pill);
  animation: hero-pending-pulse 1.2s ease-in-out infinite;
}

.hero-quote__skeleton--value {
  width: 96px;
  height: 28px;
}

.hero-quote__skeleton--note {
  width: 140px;
  height: 14px;
}

@keyframes hero-pending-pulse {
  0%,
  100% {
    opacity: 0.4;
  }

  50% {
    opacity: 1;
  }
}

.hero-quote__preparing {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
