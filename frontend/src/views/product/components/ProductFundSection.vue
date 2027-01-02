<!--
  ProductFundSection · 详情页「费率与费用」区块（原「基金资料」，2027-01 首屏重构）

  ## 为什么改名并瘦身
  - 基金类型 / 经理 / 规模 / 成立 / 晨星评级 / 股票仓位 / 基金公司 / 业绩基准已上移到
    首屏概览卡（`ProductIdentityCard.vue`），本卡不再复述；
  - 申赎费率是**分档表格**（申购按单笔金额、赎回按持有期限），不是单值事实。
    此前把首档拆成两个格子（「0.15%（100 万以下）」）既和阶梯对不上、也让用户以为
    费率就是这一个数。现在完整分档直接成两张表（首档整行加粗），这是全页费率的
    唯一出处；
  - A/C 平衡天数与业绩基准落在表下附注行；交易确认日、费率科普折叠、设提醒保留在卡尾。
  - 取数仍是 `fund-profile`（与概览卡 / 页头共用同一次缓存请求）。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { FundProfileResult } from "@/api/products";
import { fetchFundProfile } from "./productProfileCache";
import FundFeeGuide from "./FundFeeGuide.vue";
import FundTradeTimeline from "./FundTradeTimeline.vue";
import ProductAlertButton from "./ProductAlertButton.vue";
import {
  purchaseFeeLadder,
  purchaseFeeText,
  redeemFeeLadder,
  redeemFeeText
} from "./fundFeeFormat";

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

/** 申购费分档表（金额越大费率越低；固定金额档显示「1000 元/笔」） */
const purchaseTiers = computed(() =>
  purchaseFeeLadder(profile.value?.fee_rates?.purchase)
);

/** 赎回费分档表（持有越久费率越低；首档为短期惩罚档） */
const redeemTiers = computed(() =>
  redeemFeeLadder(profile.value?.fee_rates?.redeem)
);

/** 首档文案（缺失清单 / 兼容旧口径用） */
const purchaseFee = computed(() =>
  purchaseFeeText(profile.value?.fee_rates?.purchase)
);
const redeemFee = computed(() =>
  redeemFeeText(profile.value?.fee_rates?.redeem)
);

/** A/C 平衡天数：复用 fund_fee_ledger 口径（不重复计算），缺数时问号给原因 */
const acBalanceDays = computed(() => {
  const days = profile.value?.fee_rates?.ac_balance_days;
  return days == null ? null : `${days} 天`;
});
const acBalanceReason = computed(
  () => profile.value?.fee_rates?.ac_balance_reason ?? null
);

/** 未披露的费率项如实点名（缺失的分档行不渲染、不编造数字） */
const missingLabels = computed(() => {
  const p = profile.value;
  if (!p) return [];
  const missing: string[] = [];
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
    <SectionHeader title="费率与费用">
      <template #action>
        <span class="fund-section__aside"
          >申赎费率按档位计费，完整分档只在这里成表出现</span
        >
      </template>
    </SectionHeader>

    <p v-if="loading" class="section-footnote">正在读取费率…</p>

    <p v-else-if="failed || !profile" class="section-footnote">
      暂无可展示的费率数据
    </p>

    <template v-else>
      <div v-if="purchaseTiers.length || redeemTiers.length" class="fee-tables">
        <div v-if="purchaseTiers.length" class="fee-table-block">
          <h3 class="fee-table__title">
            申购费率 <span class="fee-table__sub">按单笔金额分档</span>
          </h3>
          <table class="fee-tier" aria-label="申购费率分档表">
            <thead>
              <tr>
                <th scope="col">单笔金额 M</th>
                <th scope="col">费率</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(tier, i) in purchaseTiers"
                :key="tier.condition"
                :class="{ 'is-first': i === 0 }"
              >
                <td>{{ tier.condition }}</td>
                <td>{{ tier.rate }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="redeemTiers.length" class="fee-table-block">
          <h3 class="fee-table__title">
            赎回费率 <span class="fee-table__sub">按持有期限分档</span>
          </h3>
          <table class="fee-tier" aria-label="赎回费率分档表">
            <thead>
              <tr>
                <th scope="col">持有期限 N</th>
                <th scope="col">费率</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(tier, i) in redeemTiers"
                :key="tier.condition"
                :class="{ 'is-first': i === 0 }"
              >
                <td>{{ tier.condition }}</td>
                <td>{{ tier.rate }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- 附注行：A/C 平衡天数（缺数时问号承载原因）+ 业绩基准 -->
      <dl class="fee-meta">
        <div class="fee-meta__item">
          <dt class="fee-meta__k">
            A/C 平衡天数
            <BasisTip
              v-if="acBalanceDays === null && acBalanceReason"
              :text="acBalanceReason"
              aria-label="A/C 平衡天数缺数原因"
            />
          </dt>
          <dd class="fee-meta__v">{{ acBalanceDays || DASH }}</dd>
        </div>
        <template v-if="profile.benchmark">
          <span class="fee-meta__sep" aria-hidden="true" />
          <div class="fee-meta__item fee-meta__item--wide">
            <dt class="fee-meta__k">业绩基准</dt>
            <dd class="fee-meta__v" :title="profile.benchmark">
              {{ profile.benchmark }}
            </dd>
          </div>
        </template>
      </dl>

      <p v-if="missingLabels.length" class="section-footnote">
        未披露：{{ missingLabels.join("、") }}
      </p>

      <!-- 费率科普（#1015）：费率数字之外的「怎么读」属于知识，不是数据 -->
      <FundFeeGuide />
      <FundTradeTimeline />
      <ProductAlertButton
        variant="chips"
        :symbol="symbol"
        :market="market"
        :venue="venue"
        :asset-type="assetType ?? 'fund'"
        :display-name="displayName"
      />

      <!-- 来源给站点名：费率 / 基础资料整条链路都走天天基金（#1969） -->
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

.fund-section__aside {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 两张分档表并排：申购（按金额）/ 赎回（按期限），窄屏单列 */
.fee-tables {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4) var(--space-loose);
}

.fee-table__title {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  margin: 0 0 6px;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.fee-table__sub {
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-tertiary-ink);
}

.fee-tier {
  width: 100%;
  font-size: var(--text-label);
  color: var(--text-secondary);
  border-collapse: collapse;
}

.fee-tier th,
.fee-tier td {
  padding: 7px var(--space-2);
  text-align: left;
  border-bottom: 1px solid var(--divider-default);
}

.fee-tier th {
  font-weight: 500;
  color: var(--text-tertiary-ink);
}

.fee-tier td:last-child,
.fee-tier th:last-child {
  font-family: var(--font-number, monospace);
  font-variant-numeric: tabular-nums;
  text-align: right;
}

.fee-tier tbody tr:last-child td {
  border-bottom: none;
}

/* 首档整行加粗：费率表里最常被引用的一档（申购最低档 / 赎回惩罚档） */
.fee-tier tbody tr.is-first td {
  font-weight: 500;
  color: var(--text-primary);
}

.fee-meta {
  display: flex;
  gap: var(--space-3);
  align-items: baseline;
  padding-top: var(--space-3);
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
  border-top: 1px solid var(--divider-default);
}

.fee-meta__item {
  display: inline-flex;
  gap: 6px;
  align-items: baseline;
  min-width: 0;
}

.fee-meta__item--wide {
  flex: 1;
}

.fee-meta__k {
  display: inline-flex;
  flex: none;
  gap: 4px;
  align-items: center;
}

.fee-meta__v {
  min-width: 0;
  margin: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text-secondary);
  white-space: nowrap;
}

.fee-meta__sep {
  flex: none;
  width: 1px;
  height: 11px;
  background: var(--border-default);
}

@media (width <= 760px) {
  .fee-tables {
    grid-template-columns: 1fr;
  }

  .fee-meta {
    flex-direction: column;
    gap: 4px;
    align-items: flex-start;
  }

  .fee-meta__sep {
    display: none;
  }

  .fee-meta__v {
    overflow-wrap: anywhere;
    white-space: normal;
  }
}
</style>
