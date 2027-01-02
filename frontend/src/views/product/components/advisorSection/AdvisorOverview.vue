<script setup lang="ts">
import { computed, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { AdvisorProfileResult } from "@/api/products";
import { getAdvisorPlatformLabel } from "@/constants/advisorPlatform";
import { formatPrice } from "@/utils/pricePrecision";
import {
  fmtPct,
  riskLevelText,
  riseFallClass,
  strategyText
} from "./advisorModel";
import { fetchAdvisorProfile } from "./advisorProfileCache";

/**
 * 投顾组合 · 概览（重设计 §01）。
 *
 * ## 这一块只回答「它是什么、现在什么价」
 *
 * 2026-11-26 用户实测：「最大年化、回撤这些数据同一个页面出现一次就够了。」
 * 此前这里还排着四个 KPI（成立以来 / 近一年 / 最大回撤 / 夏普比率），而 §02
 * 「收益与风险」逐个都有 —— 同一屏里每个数字出现两次，读者反而不确定该信哪个。
 *
 * 现在按**指标唯一归属**划分：
 *
 * | 内容 | 归属 |
 * |---|---|
 * | 净值 / 当日涨跌 / 净值日 | 这里（「现在什么价」只有一处） |
 * | 区间收益、回撤、波动率、夏普、成立以来、年化 | §02 收益与风险 |
 * | 平台 / 机构 / 主理人 / 风险等级 / 产品类型 / 成立日期 | §06 组合档案 |
 *
 * 保留的身份胶囊只做「一行读人」的摘要——完整属性在档案里，两处措辞刻意不同
 * （这里不写成立日期，因为它是档案属性，不是行情）。
 *
 * ## 版面：左右两栏（2027-01-01 重排）
 *
 * 此前是单列左对齐堆叠：卡片横贯整行，内容全挤在左上角、右侧大片空白
 * （用户截图反馈）。现在按「它是什么 ｜ 现在什么价」分栏，占满整张卡：
 *
 * - 左栏：身份胶囊（平台 / 机构 / 主理人 / 风险等级 / 产品类型）+ 可展开的策略说明；
 * - 右栏：净值锚点（最新净值 / 日涨跌 / 净值日），栏间竖线走全局 `.soft-col-divider`
 *   （lg 以上才画线 + 24px 内边距，窄屏两栏纵向堆叠、不画孤线）。
 *
 * 净值放右侧是为了与其它品类识别卡里的「第一数字」锚点（`ProductIdentityCard` 概览卡）同位——
 * 同一套页面语言，换品类不用重新找数字。
 *
 * ## 口径
 *
 * - 净值保留 4 位（与库内 `advisor_portfolio_navs.nav` 精度一致）；
 * - 日涨跌走文字级涨跌色 + ↑↓ 双编码（颜色不是唯一载体）；
 * - 风险等级折成五档中文（天天基金下发的是 1~5 数字码，原样渲染读不出含义），
 *   口径收口在 `advisorModel.riskLevelText`。
 */
const props = defineProps<{
  /** 平台组合码（`advisor_portfolios.code`） */
  code: string;
}>();

const loading = ref(false);
const failed = ref(false);
const profile = ref<AdvisorProfileResult | null>(null);
const strategyOpen = ref(false);

watch(
  () => props.code,
  async code => {
    if (!code) return;
    loading.value = true;
    failed.value = false;
    try {
      profile.value = await fetchAdvisorProfile(code);
    } catch {
      // 未收录 / 网络异常：整卡为空态，不影响其余区块
      profile.value = null;
      failed.value = true;
    } finally {
      loading.value = false;
    }
  },
  { immediate: true }
);

const platformLabel = computed(() =>
  profile.value ? getAdvisorPlatformLabel(profile.value.platform) : ""
);

/** 身份胶囊：缺项整颗不渲染（不写「—」占位）。
 *  **不写成立日期**：它是档案属性（§06 有），概览只回答「谁在管、什么风险」。 */
const metaItems = computed(() => {
  const p = profile.value;
  if (!p) return [];
  return [
    platformLabel.value,
    p.org_name,
    p.host ? `主理人 ${p.host}` : null,
    riskLevelText(p.risk_level),
    p.product_type
  ].filter((item): item is string => Boolean(item));
});

const strategy = computed(() => strategyText(profile.value));

/** 日涨跌：正数显式带「+」+ 上箭头，负数自带负号 + 下箭头 */
const dayChange = computed(() => {
  const value = profile.value?.return_1d;
  if (value == null) return null;
  return {
    text: `${fmtPct(value)} ${value > 0 ? "↑" : value < 0 ? "↓" : ""}`.trim(),
    class: riseFallClass(value)
  };
});
</script>

<template>
  <CardBlock class="advisor-overview">
    <SectionHeader title="概览" />

    <p v-if="loading" class="advisor-overview__hint">正在读取投顾组合资料…</p>
    <p v-else-if="failed || !profile" class="advisor-overview__hint">
      暂无可展示的投顾组合资料
    </p>

    <div v-else class="overview">
      <div class="overview__intro">
        <ul v-if="metaItems.length" class="overview__meta">
          <li v-for="item in metaItems" :key="item" class="overview__chip">
            {{ item }}
          </li>
        </ul>

        <div v-if="strategy" class="strategy" :data-open="strategyOpen">
          <p class="strategy__text">{{ strategy }}</p>
          <button
            type="button"
            class="strategy__toggle"
            :aria-expanded="strategyOpen"
            @click="strategyOpen = !strategyOpen"
          >
            {{ strategyOpen ? "收起" : "展开" }}
          </button>
        </div>
      </div>

      <!-- 净值锚点（右栏）：净值日紧贴数字（全页只在这里出现一次）。
           竖线走全局 .soft-col-divider（lg 以上才画线 + 24px 内边距，窄屏不画孤线）。 -->
      <div class="overview__quote quote soft-col-divider">
        <p class="quote__label">最新净值</p>
        <p class="quote__value">{{ formatPrice(profile.nav, "fund") }}</p>
        <p v-if="dayChange" class="quote__delta" :class="dayChange.class">
          {{ dayChange.text }}
          <span class="quote__delta-note">较前一交易日</span>
        </p>
        <p v-if="profile.nav_date" class="quote__date">
          净值日期 {{ profile.nav_date }}
        </p>
      </div>
    </div>
  </CardBlock>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.advisor-overview__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 两栏：左「它是什么」、右「现在什么价」。拉伸等高让栏间竖线贯穿整块内容区，
   两栏内容各自垂直居中——左栏只剩一行胶囊时也不会顶在角上。 */
.overview {
  display: flex;
  gap: var(--space-standard);
  align-items: stretch;

  @include bp.below("lg") {
    flex-direction: column;
    gap: var(--space-compact);
  }
}

.overview__intro {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  gap: var(--space-3);
  justify-content: center;
  min-width: 0;

  @include bp.below("lg") {
    justify-content: flex-start;
  }
}

/* 身份胶囊：平台 / 机构 / 主理人 / 风险等级 / 产品类型，一行读完「谁在管、什么风险」。
   用 --text-secondary 而不是 tertiary-ink——它是事实信息，不是注释。 */
.overview__meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin: 0;
  list-style: none;
}

.overview__chip {
  padding: 2px 10px;
  font-size: var(--text-label);
  line-height: 18px;
  color: var(--text-secondary);
  background: var(--bg-soft);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-pill);
}

/* 右栏净值锚点：数字、日涨跌、净值日纵向排成一列（与其它品类识别卡的 hero quote 同构） */
.overview__quote {
  display: flex;
  flex: 0 0 auto;
  flex-direction: column;
  justify-content: center;
  min-width: 180px;

  @include bp.below("lg") {
    min-width: 0;
  }
}

.quote__label {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.quote__value {
  margin: 2px 0 0;
  font-family: var(--font-number);
  font-size: var(--text-display);
  font-weight: 600;
  line-height: 1.1;
  color: var(--text-primary);
  letter-spacing: -0.02em;
}

.quote__delta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: baseline;
  margin: 6px 0 0;
  font-size: var(--text-small);
  font-weight: 600;

  /* 涨跌色只在数字上，不再涂「较前一交易日」这行说明 */
  &.is-rise {
    color: var(--color-rise-ink);
  }

  &.is-fall {
    color: var(--color-fall-ink);
  }
}

.quote__delta-note {
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-tertiary-ink);
}

.quote__date {
  margin: 2px 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 策略说明：两行截断，避免长文把首屏推下去 */
.strategy {
  display: flex;
  gap: var(--space-3);
  align-items: flex-start;
}

.strategy__text {
  display: -webkit-box;
  flex: 1;
  min-width: 0;
  margin: 0;
  overflow: hidden;
  -webkit-line-clamp: 2;
  font-size: var(--text-label);
  line-height: 1.75;
  color: var(--text-secondary);
  -webkit-box-orient: vertical;
}

.strategy[data-open="true"] .strategy__text {
  -webkit-line-clamp: unset;
}

.strategy__toggle {
  flex: 0 0 auto;
  padding: 0;
  font-size: var(--text-label);
  color: var(--color-primary-ink);
  white-space: nowrap;
  cursor: pointer;
  background: none;
  border: none;

  &:hover {
    text-decoration: underline;
  }
}
</style>
