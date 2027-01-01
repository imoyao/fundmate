<script setup lang="ts">
import { computed, ref, watch } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import CardBlock from "@/components/CardBlock/index.vue";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { FundProfileResult } from "@/api/products";
import { fetchFundProfile } from "./productProfileCache";
import { managerSymbol, productRoute } from "@/utils/productIdentity";
import FundFeeGuide from "./FundFeeGuide.vue";
import FundTradeTimeline from "./FundTradeTimeline.vue";
import ProductAlertButton from "./ProductAlertButton.vue";
import {
  purchaseFeeText,
  redeemFeeLadder,
  redeemFeeText
} from "./fundFeeFormat";
import { formatRatingDeltaText, formatRatingText } from "./fundRatingFormat";
import { formatEquityPositionText } from "./fundPositionFormat";

/**
 * 详情页「基金资料」区块（#1968 · 设计 §5 C 区块）。
 *
 * 取数一次到位：`GET /api/products/fund-profile/` 把净值、日涨跌、费率、经理、类型、
 * 规模打包返回——这些原先要么没有端点（经理）、要么要串行两三次（净值 + 前一日净值）。
 *
 * 首屏三项（单位净值 / 日涨跌 / 净值日期）自 #1734 起归首屏识别卡的 hero 锚点
 * （`heroSection/ProductHeroQuote.vue`），本卡只留「概况 / 费率」事实格，不再复述。
 * 与 hero 共用同一次 `fund-profile` 请求（`productProfileCache`）。
 *
 * 口径与降级：
 * - **「我的成本 / 持有收益」不在这里重复渲染**——它属于持仓区块（#1966 的
 *   `ProductPositionSection`），同一份持仓取一次即可，两处各拉一遍是自找的 N+1；
 * - `change_pct` 为 null 意为「**前一日净值缺失**」，不是「今天没涨」，故显示「—」；
 * - 类型 / 经理 / 规模等参考信息缺失逐项降级为「—」，**不用 mock 顶替**（G1 教训）。
 */

const props = defineProps<{
  symbol: string;
  market?: string | null;
  venue?: string | null;
  assetType?: string | null;
  displayName?: string | null;
}>();

const loading = ref(false);
const profile = ref<FundProfileResult | null>(null);
const failed = ref(false);

const DASH = "—";

/** 费率文案与阶梯（#1015）：口径（小数费率、半开区间、取最小档）全在纯函数里，
 *  组件只管取数与渲染——旧实现把 `rows[0]` 当首档、把 `start_day` 当条件，
 *  接口换个顺序就会把「持有 2 年以上 0%」显示成赎回费率。 */
const purchaseFee = computed(() =>
  purchaseFeeText(profile.value?.fee_rates?.purchase)
);

const redeemFee = computed(() =>
  redeemFeeText(profile.value?.fee_rates?.redeem)
);

/** 赎回费阶梯明细：折叠区里解释「格子里为什么只有一个数」 */
const redeemTiers = computed(() =>
  redeemFeeLadder(profile.value?.fee_rates?.redeem)
);

/** A/C 平衡天数：复用 fund_fee_ledger 口径（不重复计算），缺数时问号给原因 */
const acBalanceDays = computed(() => {
  const days = profile.value?.fee_rates?.ac_balance_days;
  return days == null ? null : `${days} 天`;
});
const acBalanceReason = computed(
  () => profile.value?.fee_rates?.ac_balance_reason ?? null
);

/** 基金经理列表：接口缺字段时为 null（FundProfileResult 契约：缺失一律降级），
 *  统一收敛为空数组——模板不裸取 .length（#2191：缺字段时渲染抛错，Vue 中止
 *  更新，整个区块永远停在「正在读取」）。 */
const managerList = computed(() => profile.value?.managers ?? []);

/** 晨星评级文案（#1440）：口径与守卫都在纯函数里（`fundRatingFormat.ts`），
 *  组件只做取数——模板里内联的 `v-if` 没人能钉住「缺失 ≠ 0 星」这类口径。 */
const ratingText = computed(() =>
  formatRatingText(profile.value?.morningstar_rating)
);

/** 评级较上期的变化：只表达方向与幅度（上期值不展示——当期值列不存历史）。 */
const ratingDeltaText = computed(() =>
  formatRatingDeltaText(profile.value?.morningstar_rating_delta)
);

/** 规模退档到季报期末净资产时的报告期（YYYY-MM 或 YYYYQn）。
 *  `funds.scale` 当期值（规模榜覆盖）没有报告期，此处为空串不标。 */
const scaleAsOfText = computed(() => {
  const raw = profile.value?.scale_as_of;
  if (!raw) return "";
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return "";
  return `${date.getFullYear()}Q${Math.floor(date.getMonth() / 3) + 1}`;
});

/** 股票仓位（源 GitHub imoyao/fundmate#3700）：口径与降级都在纯函数里
 *  （`fundPositionFormat.ts`）——报告期随值一起念，缺失显示「—」而不是 0%。 */
const equityPositionText = computed(() =>
  formatEquityPositionText(
    profile.value?.equity_position,
    profile.value?.equity_position_period
  )
);

/**
 * 缺失字段不占格（2027-01-01 审计）：十个格子里类型/仓位/成立日期等五六个全是
 * 「—」时，第一行变成一排横杠，有值的字段（经理/规模/费率）反而被挤到后排。
 * 纯缺失的格子直接不渲染，缺席汇总成一条脚注如实告知——口径与持有人区块
 * 「未披露项」一致：缺失如实缺席，不用 mock 顶替（G1 教训）。
 * A/C 平衡天数格例外：缺数时问号承载原因，比缺席更有解释力，恒渲染。
 */
const missingLabels = computed(() => {
  const p = profile.value;
  if (!p) return [];
  const missing: string[] = [];
  if (!p.fund_type) missing.push("基金类型");
  if (!p.company) missing.push("基金公司");
  if (!managerList.value.length) missing.push("基金经理");
  if (p.scale == null) missing.push("规模");
  if (!equityPositionText.value) missing.push("股票仓位");
  if (!p.create_time) missing.push("成立日期");
  if (!ratingText.value) missing.push("晨星评级");
  if (!purchaseFee.value) missing.push("申购费率");
  if (!redeemFee.value) missing.push("赎回费率");
  if (!p.benchmark) missing.push("业绩基准");
  return missing;
});

async function load() {
  if (!props.symbol) return;
  loading.value = true;
  failed.value = false;
  try {
    profile.value = await fetchFundProfile(props.symbol);
  } catch {
    // 非基金代码 / 未收录 / 网络异常：统一降级为空态，不影响详情页其余区块
    profile.value = null;
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

watch(() => props.symbol, load, { immediate: true });
</script>

<template>
  <CardBlock class="fund-section">
    <SectionHeader title="基金资料" />

    <p v-if="loading" class="section-footnote">正在读取基金资料…</p>

    <p v-else-if="failed || !profile" class="section-footnote">
      暂无可展示的基金资料
    </p>

    <template v-else>
      <!-- 单位净值 / 日涨跌 / 净值日期已上移到首屏识别卡的 hero 锚点（#1734）：
           全页只出现一处，本卡不再复述（同「指标唯一归属」口径）。 -->
      <dl class="facts-grid">
        <!-- 纯缺失字段不渲染（2027-01-01 审计，缺席汇总见下方「未披露」脚注）；
             A/C 平衡天数格例外恒渲染（缺数时问号承载原因）。 -->
        <div v-if="profile.fund_type" class="facts-grid__cell">
          <dt class="facts-grid__label">基金类型</dt>
          <dd class="facts-grid__value">{{ profile.fund_type }}</dd>
        </div>
        <div v-if="profile.company" class="facts-grid__cell">
          <dt class="facts-grid__label">基金公司</dt>
          <dd class="facts-grid__value">{{ profile.company }}</dd>
        </div>
        <div v-if="managerList.length" class="facts-grid__cell">
          <dt class="facts-grid__label">基金经理</dt>
          <dd class="facts-grid__value facts-grid__value--wrap">
            <template v-for="(m, i) in managerList" :key="m.mgr_code">
              <span v-if="i > 0" aria-hidden="true">、</span>
              <!-- 反向联动（2026-12-17）：基金详情 → 经理详情；经理页的任职基金
                   列表已能跳回来，这里补上回程，消除两页孤岛。
                   mgr_code 是库内裸码，经理页 URL 用 MGR_ 命名空间（#1286）。 -->
              <RouterLink
                class="fund-section__manager-link"
                :to="
                  productRoute({
                    assetType: 'manager',
                    symbol: managerSymbol(m.mgr_code)
                  })
                "
                >{{ m.name }}</RouterLink
              >
            </template>
          </dd>
        </div>
        <div v-if="profile.scale != null" class="facts-grid__cell">
          <dt class="facts-grid__label">规模</dt>
          <dd class="facts-grid__value">
            {{ profile.scale.toFixed(2) }} 亿元<span
              v-if="scaleAsOfText"
              class="facts-grid__note"
              >（{{ scaleAsOfText }}）</span
            >
          </dd>
        </div>
        <div v-if="equityPositionText" class="facts-grid__cell">
          <dt class="facts-grid__label">股票仓位</dt>
          <dd class="facts-grid__value facts-grid__value--wrap">
            {{ equityPositionText }}
          </dd>
        </div>
        <div v-if="profile.create_time" class="facts-grid__cell">
          <dt class="facts-grid__label">成立日期</dt>
          <dd class="facts-grid__value">{{ profile.create_time }}</dd>
        </div>
        <!-- 晨星 3 年期星级（#1440）：源为东财评级总汇页，与净值/费率链路不同源，
             故在格内自带机构与期限口径，不并入页脚「数据来源」标签。 -->
        <div v-if="ratingText" class="facts-grid__cell">
          <dt class="facts-grid__label">晨星评级</dt>
          <dd class="facts-grid__value facts-grid__value--wrap">
            {{ ratingText
            }}<span v-if="ratingDeltaText" class="fund-section__tier"
              >（{{ ratingDeltaText }}）</span
            >
          </dd>
        </div>
        <!-- 费率两格只在格内给「最低一档 + 适用条件」，口径说明与阶梯明细收在下方
             折叠区（#1015）：14px 的格子里塞不下「按金额分档、赎回费首档是惩罚档」
             这类话，硬塞会让两行数字变成一片小字。 -->
        <div v-if="purchaseFee" class="facts-grid__cell">
          <dt class="facts-grid__label">申购费率</dt>
          <dd class="facts-grid__value facts-grid__value--wrap">
            {{ purchaseFee.rate
            }}<span class="fund-section__tier"
              >（{{ purchaseFee.condition
              }}<template v-if="purchaseFee.tiered">，分档递减</template
              >）</span
            >
          </dd>
        </div>
        <div v-if="redeemFee" class="facts-grid__cell">
          <dt class="facts-grid__label">赎回费率</dt>
          <dd class="facts-grid__value facts-grid__value--wrap">
            {{ redeemFee.rate
            }}<span class="fund-section__tier"
              >（{{ redeemFee.condition
              }}<template v-if="redeemFee.tiered">，分档递减</template>）</span
            >
          </dd>
        </div>
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">
            A/C 平衡天数
            <BasisTip
              v-if="acBalanceDays === null && acBalanceReason"
              :text="acBalanceReason"
              aria-label="A/C 平衡天数缺数原因"
            />
          </dt>
          <dd class="facts-grid__value">
            {{ acBalanceDays || DASH }}
          </dd>
        </div>
        <div
          v-if="profile.benchmark"
          class="fund-section__fact facts-grid__cell--wide"
        >
          <dt class="facts-grid__label">业绩基准</dt>
          <dd class="facts-grid__value facts-grid__value--wrap">
            {{ profile.benchmark }}
          </dd>
        </div>
      </dl>

      <!-- 缺席如实告知（与持有人区块「未披露项」同口径）：只报名，不编值 -->
      <p v-if="missingLabels.length" class="section-footnote">
        未披露：{{ missingLabels.join("、") }}
      </p>

      <!-- 费率科普（#1015）：唯一没有后端字段归属的维度——费率数字属 data，
           「怎么读」属知识，故落在前端静态文案里（子组件，主区块不再长行数）。 -->
      <FundFeeGuide :tiers="redeemTiers" />
      <FundTradeTimeline />
      <ProductAlertButton
        variant="chips"
        :symbol="symbol"
        :market="market"
        :venue="venue"
        :asset-type="assetType ?? 'fund'"
        :display-name="displayName"
      />

      <!-- 来源给站点名：净值 / 费率 / 基础资料整条链路都走天天基金（#1969） -->
      <p class="section-footnote">数据来源：{{ profile.source }}</p>
    </template>
  </CardBlock>
</template>

<style scoped>
.fund-section {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

/* 整句型字段跨列占满整行（业绩基准）。网格是 `minmax(140px, 1fr)`，
   业绩基准那类「沪深300指数收益率*85% + 中证500指数收益率*15%」的整句描述
   挤在 140px 里只能疯狂换行——不是「必要的折行」，是被窄格逼出来的逐字断行。
   它本来就是一个段落，不是指标卡，让它独占一行。 */

.fund-section__tier {
  margin-left: var(--space-1);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 经理名 → 经理详情（2026-12-17 双向联动）：与基金详情↔经理页互跳，消除页面孤岛。
   基金页不再挂「代表作」小标（owner 2026-12-22 纠偏）：代表作只在经理详情页展示，
   这里跟在经理名后的小标「莫名其妙」，整块去掉。 */
.fund-section__manager-link {
  color: var(--brand-ink);
  text-underline-offset: 2px;

  &:hover {
    text-decoration: underline;
  }

  &:focus-visible {
    outline: 2px solid var(--brand-700);
    outline-offset: 2px;
  }
}

/* 规模退档到季报值时的报告期标记（「436.72 亿元（2026Q3）」）：弱化到辅助级，
   它修饰的是同一条数据的口径，不是新数值 */
.facts-grid__note {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 费率科普折叠（#1015）的样式在 `FundFeeGuide.vue` 里——它是独立的可点区块，
   与本次指标格无关，留在本文件会把「资料网格」和「科普」两套规则混在一起。 */
</style>
