<!--
  P4 证据核对页正文（#4177）：把 P0 #4165 的六个事实维度逐项呈现，
  与单文件 HTML 的「证据核对」页同口径、同顺序。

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

    <section class="rev__card" data-evidence="holder_structure">
      <div class="rev__head">
        <h3>③ 持有人结构</h3>
        <span class="rev__cov" :class="covClass(holder)">{{
          covLabel(holder)
        }}</span>
      </div>
      <p class="rev__mini">
        本地无半年报 / 年报持有人结构数据源，全部字段留空。
      </p>
      <p class="rev__miss">
        机构占比 / 个人占比 / 经理自持 / 内部员工持有：均为空。
      </p>
      <p class="rev__miss">{{ missingReason(holder) }}</p>
      <p class="rev__src">
        来源：{{ holder?.basis || "P0 事实层 · 数据源未接入" }}
      </p>
    </section>

    <section class="rev__card" data-evidence="profit_fees">
      <div class="rev__head">
        <h3>④ 财务利润与费用</h3>
        <span class="rev__cov" :class="covClass(profit)">{{
          covLabel(profit)
        }}</span>
      </div>
      <p class="rev__mini">
        利润类字段无定期报告数据源，保持为空；仅展示费率快照，不等同本期实际计提金额。
      </p>
      <p class="rev__miss">
        本期利润 / 已实现收益 / 公允价值变动 / 交易费用率：{{
          profit?.statement_reason || "无定期报告数据源"
        }}
      </p>
      <table v-if="profit?.fees?.available" class="rev__table">
        <thead>
          <tr>
            <th>运作费率快照</th>
            <th class="is-num">年化费率</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>管理费</td>
            <td class="is-num">{{ pct(profit.fees.management_fee_pct, 4) }}</td>
          </tr>
          <tr>
            <td>托管费</td>
            <td class="is-num">{{ pct(profit.fees.custody_fee_pct, 4) }}</td>
          </tr>
          <tr>
            <td>销售服务费</td>
            <td class="is-num">
              {{ pct(profit.fees.sales_service_fee_pct, 4) }}
            </td>
          </tr>
          <tr>
            <td>合计年化费率</td>
            <td class="is-num">
              {{ pct(profit.fees.total_operating_fee_pct, 4) }}
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="rev__miss">{{ missingReason(profit) }}</p>
      <p class="rev__src">
        来源：{{ profit?.basis || "P0 事实层 · fee_ratios 费率快照" }}
      </p>
    </section>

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

    <section class="rev__card" data-evidence="evidence_anchors">
      <div class="rev__head">
        <h3>⑥ 季报原文证据锚点</h3>
        <span class="rev__cov" :class="covClass(anchors)">{{
          covLabel(anchors)
        }}</span>
      </div>
      <template v-if="anchors?.available">
        <p class="rev__mini">
          摘录自季报原文的可定位引句，共
          {{ anchors.anchors?.length || 0 }} 条；公告标题上游未提供时如实留空。
        </p>
        <p class="rev__meta">
          来源：{{ anchors.source?.report_date || "—" }} ·
          {{ anchors.source?.report_type || "—" }} ·
          {{ anchors.source?.fund_name || anchors.source?.fund_code || "—" }} ·
          {{ anchors.source?.data_source || "—" }}
          <template v-if="anchors.source?.title_note">
            · {{ anchors.source.title_note }}</template
          >
        </p>
        <div
          v-for="(item, idx) in anchors.anchors || []"
          :key="idx"
          class="rev__quote"
        >
          <p class="rev__meta">
            {{ item.industry || item.node_type || "原文摘录" }} ·
            {{ item.quote_matched ? "引句已定位" : "引句未定位" }}
          </p>
          <blockquote>{{ item.quote }}</blockquote>
        </div>
        <p v-if="!anchors.anchors?.length" class="rev__miss">
          {{ anchors.reason || "快照可用但无可定位引句" }}
        </p>
      </template>
      <p v-else class="rev__miss">{{ missingReason(anchors) }}</p>
      <p class="rev__src">
        来源：{{ anchors?.basis_note || "P0 事实层 · manager_say_do_cache" }}
      </p>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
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
  EvidenceAnchors,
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
const anchors = computed(() => props.report.evidence_anchors);

const blocks = computed(() => [
  holdings.value,
  scale.value,
  holder.value,
  profit.value,
  peer.value,
  anchors.value
]);
const coverageSummary = computed(() => {
  const list = blocks.value.map(b => b?.coverage || "unavailable");
  const avail = list.filter(c => c === "available").length;
  const part = list.filter(c => c === "partial").length;
  return `六项证据中 ${avail} 项可核对、${part} 项部分可核对、${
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
