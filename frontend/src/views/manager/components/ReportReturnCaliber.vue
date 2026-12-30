<!--
  P6-2 两块独立的收益口径卡片（#4195）：⑧ 基金层面收益口径 / ⑨ 用户账户 XIRR。
  分母不同：前者是基金持有人整体（本期加权平均净值利润率 / 盈利投资者占比 / 规模三分解），
  后者是本家庭账户持有该基金的现金流年化；口径说明分开，不混用、不互相冒充。
-->
<template>
  <section class="rev__card" data-evidence="fund_return_caliber">
    <div class="rev__head">
      <h3>⑧ 基金层面收益口径</h3>
      <span class="rev__cov" :class="covClass(fund)">{{ covLabel(fund) }}</span>
    </div>
    <template v-if="fund?.available">
      <p class="rev__mini">
        报告期 {{ fund.period || "—" }}；资金加权近似
        {{ pct(fund.weighted_avg_nav_profit_rate, 2, true) }} 与份额净值增长率
        {{ pct(fund.nav_growth_rate, 2, true) }} 分列；口径为基金持有人整体。
      </p>
      <p v-if="fund.holder_return_gap_interpretation" class="rev__mini">
        {{ fund.holder_return_gap_interpretation }}
      </p>
      <table class="rev__table">
        <thead>
          <tr>
            <th>指标</th>
            <th class="is-num">数值</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in fundRows" :key="row.label">
            <td>{{ row.label }}</td>
            <td class="is-num" :class="row.tone">{{ row.value }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="fund.scale_decomposition?.reason" class="rev__miss">
        {{ fund.scale_decomposition.reason }}
      </p>
    </template>
    <template v-else>
      <p class="rev__mini">
        基金层面资金加权 / 时间加权 / 盈利投资者占比均无源，保持空白。
      </p>
      <p class="rev__miss">{{ missingReason(fund) }}</p>
    </template>
    <p class="rev__src">
      来源：{{ fund?.basis || "P6-2 事实层 · 定期报告正文" }}
    </p>
  </section>

  <section class="rev__card" data-evidence="account_return_caliber">
    <div class="rev__head">
      <h3>⑨ 用户账户 XIRR</h3>
      <span class="rev__cov" :class="covClass(account)">{{
        covLabel(account)
      }}</span>
    </div>
    <template v-if="account?.available">
      <p class="rev__mini">
        账户层面资金加权年化 {{ pct(account.xirr, 2, true) }}（现金流
        {{ account.cashflow_count ?? "—" }}
        笔）；仅统计本家庭账户持有该基金的现金流。
      </p>
      <table class="rev__table">
        <thead>
          <tr>
            <th>项目</th>
            <th class="is-num">数值</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>年化资金加权（XIRR）</td>
            <td class="is-num" :class="tone(account.xirr)">
              {{ pct(account.xirr, 2, true) }}
            </td>
          </tr>
          <tr>
            <td>现金流笔数</td>
            <td class="is-num">{{ account.cashflow_count ?? "—" }}</td>
          </tr>
          <tr>
            <td>统计口径</td>
            <td>本家庭账户跨账户合并现金流与当前市值</td>
          </tr>
        </tbody>
      </table>
    </template>
    <template v-else>
      <p class="rev__mini">
        账户层面 XIRR 无源或当前账户未持有该基金，显式留空，不以 0 冒充。
      </p>
      <p class="rev__miss">
        {{ account?.reason || "当前家庭账户无对应现金流" }}
      </p>
    </template>
    <p class="rev__src">
      来源：{{
        account?.basis || "P6-2 事实层 · 用户账户现金流（不进共享缓存）"
      }}
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import {
  covClass,
  covLabel,
  fmt,
  missingReason,
  pct,
  tone
} from "../composables/useManagerReportEvidence";
import type {
  EvidenceAccountReturnCaliber,
  EvidenceFundReturnCaliber
} from "@/api/products/managerEvidence";

defineOptions({ name: "ReportReturnCaliber" });

const props = defineProps<{
  fund?: EvidenceFundReturnCaliber;
  account?: EvidenceAccountReturnCaliber;
}>();

const fund = computed(() => props.fund);
const account = computed(() => props.account);
const amount = (value: unknown) =>
  value === null || value === undefined || !Number.isFinite(Number(value))
    ? "—"
    : `¥${Number(value).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

const fundRows = computed(() => {
  const f = fund.value;
  if (!f?.available) return [];
  const s = f.scale_decomposition;
  const profitYi =
    s?.period_profit_yuan === null || s?.period_profit_yuan === undefined
      ? null
      : Number(s.period_profit_yuan) / 1e8;
  return [
    {
      label: "本期加权平均净值利润率（资金加权近似）",
      value: pct(f.weighted_avg_nav_profit_rate, 2, true),
      tone: tone(f.weighted_avg_nav_profit_rate)
    },
    {
      label: "本期基金份额净值增长率（时间加权）",
      value: pct(f.nav_growth_rate, 2, true),
      tone: tone(f.nav_growth_rate)
    },
    {
      label: "持有人收益 − 净值增长（百分点）",
      value:
        f.holder_return_gap_pp === null || f.holder_return_gap_pp === undefined
          ? "—"
          : `${fmt(f.holder_return_gap_pp, 2, true)} 个百分点`,
      tone: tone(f.holder_return_gap_pp)
    },
    {
      label: "过去一年盈利投资者占比",
      value: pct(f.profitable_investor_ratio),
      tone: ""
    },
    {
      label: "期初净资产（亿元）",
      value: fmt(s?.begin_net_assets_yi, 4),
      tone: ""
    },
    { label: "本期利润（亿元）", value: fmt(profitYi, 4), tone: "" },
    {
      label: "净申赎倒轧（亿元）",
      value: fmt(s?.net_subscription_implied_yi, 4),
      tone: ""
    },
    {
      label: "期末净资产（亿元）",
      value: fmt(s?.end_net_assets_yi, 4),
      tone: ""
    },
    {
      label: "本期利润（元，利润表原值）",
      value: amount(s?.period_profit_yuan),
      tone: ""
    }
  ];
});
</script>

<style lang="scss" src="./reportEvidence.scss"></style>
