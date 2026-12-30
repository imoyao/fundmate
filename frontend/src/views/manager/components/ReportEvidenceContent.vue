<!--
  P4 证据核对页正文（#4177）：把 P0 #4165 的五个事实维度逐项呈现，
  与单文件 HTML 的「证据核对」页同口径、同顺序；言行一致归基金详情页展示，
  深度报告事实层仍保留季报原文锚点供叙事引用。

  纪律：只读展示，不做二次计算；缺值一律「—」+ reason，不填 0、不估算；
  同类分位只给数值不做好坏染色，运作费率快照不等同本期实际计提。
-->
<template>
  <div class="rev">
    <div class="rev__summary"><b>小结：</b>{{ coverageSummary }}</div>

    <section class="rev__card" data-evidence="holdings_detail">
      <div class="rev__head">
        <h3>① 持仓明细与行业集中度</h3>
        <span class="rev__cov" :class="covClass(holdings)">{{
          covLabel(holdings)
        }}</span>
      </div>
      <template v-if="holdings?.available">
        <p class="rev__mini">
          最新披露前十大占净值比
          {{
            pct(holdings.holdings?.top10_ratio)
          }}；重合度与基准偏离按各自口径单独标注。
        </p>
        <h4>前十大重仓</h4>
        <p class="rev__meta">
          报告期 {{ holdings.holdings?.period || "—" }} · 披露
          {{ holdings.holdings?.stock_count ?? "—" }} 只 · 前十大合计
          {{ pct(holdings.holdings?.top10_ratio) }}
        </p>
        <table v-if="topHoldings.length" class="rev__table">
          <thead>
            <tr>
              <th>排名</th>
              <th>股票</th>
              <th>代码</th>
              <th class="is-num">占净值比</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, idx) in topHoldings" :key="row.stock_code || idx">
              <td>{{ row.rank ?? idx + 1 }}</td>
              <td>{{ row.stock_name || row.stock_code || "—" }}</td>
              <td>{{ row.stock_code || "—" }}</td>
              <td class="is-num">{{ pct(row.ratio_in_nv) }}</td>
            </tr>
          </tbody>
        </table>
        <h4>行业集中度</h4>
        <p v-if="holdings.industry?.available" class="rev__meta">
          {{ holdings.industry.scheme_label || holdings.industry.scheme }} ·
          {{ holdings.industry.report_period }} · CR3
          {{ fmt(holdings.industry.cr3) }}% · CR5
          {{ fmt(holdings.industry.cr5) }}% · HHI
          {{ fmt(holdings.industry.hhi, 4) }}
        </p>
        <p v-else class="rev__miss">
          行业集中度：{{ holdings.industry?.reason || "无行业配置披露" }}
        </p>
        <table
          v-if="holdings.industry?.available && industryRows.length"
          class="rev__table"
        >
          <thead>
            <tr>
              <th>行业</th>
              <th class="is-num">占净值比</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(row, idx) in industryRows"
              :key="row.industry_name || idx"
            >
              <td>{{ row.industry_name || "—" }}</td>
              <td class="is-num">{{ pct(row.ratio_in_nv) }}</td>
            </tr>
          </tbody>
        </table>
        <div class="rev__pair">
          <p class="rev__meta">
            {{ overlap }}
          </p>
          <p class="rev__meta">
            {{ deviation }}
          </p>
        </div>
      </template>
      <p v-else class="rev__miss">{{ missingReason(holdings) }}</p>
      <p class="rev__src">
        来源：{{
          holdings?.basis_note ||
          "P0 事实层 · fund_holdings / fund_industry_allocs"
        }}
      </p>
    </section>

    <section class="rev__card" data-evidence="scale_capacity">
      <div class="rev__head">
        <h3>② 规模路径与容量</h3>
        <span class="rev__cov" :class="covClass(scale)">{{
          covLabel(scale)
        }}</span>
      </div>
      <template v-if="scale?.available">
        <p class="rev__mini">
          最新一期 {{ scale.latest_period || "—" }} 净资产
          {{ fmt(scale.latest_net_assets_yi, 2) }} 亿元； 环比
          {{ pct(scale.growth?.qoq_pct, 2, true) }}，同比
          {{ pct(scale.growth?.yoy_pct, 2, true) }}。
        </p>
        <table v-if="scale.series?.length" class="rev__table">
          <thead>
            <tr>
              <th>报告期</th>
              <th class="is-num">净资产（亿元）</th>
              <th class="is-num">份额（亿份）</th>
              <th class="is-num">环比</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(row, idx) in scale.series"
              :key="row.report_date || idx"
            >
              <td>{{ row.report_date || "—" }}</td>
              <td class="is-num">{{ fmt(row.net_assets_yi, 4) }}</td>
              <td class="is-num">{{ fmt(row.total_shares_yi, 4) }}</td>
              <td class="is-num" :class="tone(row.qoq_growth_pct)">
                {{ pct(row.qoq_growth_pct, 2, true) }}
              </td>
            </tr>
          </tbody>
        </table>
        <h4>容量约束信号</h4>
        <table v-if="scale.capacity_signals?.length" class="rev__table">
          <thead>
            <tr>
              <th>信号</th>
              <th class="is-num">观测值</th>
              <th class="is-num">阈值</th>
              <th>状态</th>
              <th>说明</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(sig, idx) in scale.capacity_signals"
              :key="sig.key || idx"
            >
              <td>{{ sig.label || "—" }}</td>
              <td class="is-num">{{ pct(sig.observed, 2, true) }}</td>
              <td class="is-num">{{ pct(sig.threshold) }}</td>
              <td>
                {{
                  sig.triggered === null || sig.triggered === undefined
                    ? "—"
                    : sig.triggered
                      ? "触发"
                      : "未触发"
                }}
              </td>
              <td>{{ sig.reason || "—" }}</td>
            </tr>
          </tbody>
        </table>
      </template>
      <p v-else class="rev__miss">{{ missingReason(scale) }}</p>
      <p class="rev__src">
        来源：{{ scale?.basis_note || "P0 事实层 · fund_scale_history" }}
      </p>
    </section>

    <ReportHolderProfit :holder="holder" :profit="profit" />

    <section class="rev__card" data-evidence="peer_quantiles">
      <div class="rev__head">
        <h3>⑤ 同类参照系分位</h3>
        <span class="rev__cov" :class="covClass(peer)">{{
          covLabel(peer)
        }}</span>
      </div>
      <template v-if="peer?.available">
        <p class="rev__mini">
          同类为 {{ peer.peer_definition?.fund_type_name || "—" }}（{{
            peer.peer_definition?.basis || "acc_nav"
          }}，样本不足不给分位）；分位为升序位置，只给数值不做好坏染色。
        </p>
        <table class="rev__table">
          <thead>
            <tr>
              <th>指标</th>
              <th class="is-num">自身值</th>
              <th class="is-num">同类分位</th>
              <th class="is-num">样本量</th>
              <th>说明</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in peers" :key="row.label">
              <td>{{ row.label }}</td>
              <td class="is-num">{{ row.value }}</td>
              <td class="is-num">{{ row.percentile }}</td>
              <td class="is-num">{{ row.poolSize }}</td>
              <td>{{ row.reason }}</td>
            </tr>
          </tbody>
        </table>
      </template>
      <p v-else class="rev__miss">{{ missingReason(peer) }}</p>
      <p class="rev__src">
        来源：{{ peer?.basis || "P0 事实层 · fund_risk_metrics" }}
      </p>
    </section>

    <ReportReturnCaliber
      :fund="report.fund_return_caliber"
      :account="report.account_return_caliber"
    />
    <ReportEvidenceDeep
      :matrix="report.product_matrix"
      :layers="report.holding_layers"
    />
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import ReportEvidenceDeep from "./ReportEvidenceDeep.vue";
import ReportHolderProfit from "./ReportHolderProfit.vue";
import ReportReturnCaliber from "./ReportReturnCaliber.vue";
import {
  covClass,
  covLabel,
  deviationText,
  fmt,
  missingReason,
  overlapText,
  peerRows,
  pct,
  tone
} from "../composables/useManagerReportEvidence";
import type {
  EvidenceCoverage,
  EvidenceHolderStructure,
  EvidenceHoldingsDetail,
  EvidencePeerQuantiles,
  EvidenceProfitFees,
  EvidenceScaleCapacity,
  ManagerDeepAnalysisResult
} from "@/api/products/managerDeep";

defineOptions({ name: "ReportEvidenceContent" });

const props = defineProps<{
  report: ManagerDeepAnalysisResult;
}>();

const holdings = computed(() => props.report.holdings_detail);
const scale = computed(() => props.report.scale_capacity);
const holder = computed(() => props.report.holder_structure);
const profit = computed(() => props.report.profit_fees);
const peer = computed(() => props.report.peer_quantiles);

const blocks = computed(() => [
  holdings.value,
  scale.value,
  holder.value,
  profit.value,
  peer.value
]);
const coverageSummary = computed(() => {
  const list = blocks.value.map(b => b?.coverage || "unavailable");
  const avail = list.filter(c => c === "available").length;
  const part = list.filter(c => c === "partial").length;
  return `五项证据中 ${avail} 项可核对、${part} 项部分可核对、${
    list.length - avail - part
  } 项无数据；缺失项保留原因，不以 0 或估算值补齐。`;
});

const topHoldings = computed(
  () => holdings.value?.holdings?.top_holdings || []
);
const industryRows = computed(() =>
  (holdings.value?.industry?.items || []).slice(0, 8)
);

const overlap = computed(() => overlapText(holdings.value));
const deviation = computed(() => deviationText(holdings.value));
const peers = computed(() => peerRows(peer.value));
</script>

<style lang="scss" src="./reportEvidence.scss"></style>
