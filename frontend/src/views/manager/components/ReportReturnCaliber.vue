<!--
  P6-2 基金层面收益口径卡片（#4195）：⑧ 基金持有人整体
  （本期加权平均净值利润率 / 份额净值增长率 / 盈利投资者占比 / 规模三分解）。
  用户账户 XIRR 归基金详情页「持有年化」唯一出口，不进经理深度研究报告。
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
      来源：{{ sourceText(fund?.basis, "本地定期报告正文") }}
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
  sourceText,
  tone
} from "../composables/useManagerReportEvidence";
import type { EvidenceFundReturnCaliber } from "@/api/products/managerEvidence";

defineOptions({ name: "ReportReturnCaliber" });

const props = defineProps<{
  fund?: EvidenceFundReturnCaliber;
}>();

const fund = computed(() => props.fund);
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
