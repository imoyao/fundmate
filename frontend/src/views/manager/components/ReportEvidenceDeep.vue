<!--
  P6-2 证据深化页（#4195）：⑦ 在管产品横向矩阵 / ⑩ 言行一致性判定表 / ⑪ 持仓分层与交易纪律。
  只读展示，缺失显式「—」+ reason，不填 0、不估算；分位只给数值不做好坏染色；
  判定表四档枚举来自确定性规则，引句原文随行可回溯；公开态不引入买卖口吻。
-->
<template>
  <section class="rev__card" data-evidence="product_matrix">
    <div class="rev__head">
      <h3>⑦ 在管产品横向矩阵</h3>
      <span class="rev__cov" :class="covClass(matrix)">{{
        covLabel(matrix)
      }}</span>
    </div>
    <template v-if="matrix?.available && matrix.rows?.length">
      <p class="rev__mini">
        在管基金 {{ matrix.rows.length }} 只；A/C 份额按独立代码列示、不合并；
        股票仓位等字段无源保持「—」+ reason，分位只给数值不做好坏染色。
      </p>
      <p class="rev__miss">{{ matrix.unavailable_reason }}</p>
      <table class="rev__table">
        <thead>
          <tr>
            <th>代码</th>
            <th>基金</th>
            <th class="is-num">任期年化</th>
            <th class="is-num">最大回撤</th>
            <th class="is-num">规模（亿元）</th>
            <th class="is-num">股票仓位</th>
            <th class="is-num">机构占比</th>
            <th>经理自持区间</th>
            <th class="is-num">年化费率</th>
            <th class="is-num">同类分位</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in matrix.rows" :key="row.fund_code || '—'">
            <td>{{ row.fund_code || "—" }}</td>
            <td>{{ row.fund_name || "—" }}</td>
            <td class="is-num" :class="tone(row.tenure_annual_return)">
              {{ pct(row.tenure_annual_return, 2, true) }}
            </td>
            <td class="is-num">{{ pct(row.max_drawdown) }}</td>
            <td class="is-num">{{ fmt(row.net_assets_yi) }}</td>
            <td class="is-num">{{ pct(row.equity_position_ratio) }}</td>
            <td class="is-num">{{ pct(row.institution_ratio) }}</td>
            <td>{{ row.manager_holding_range || "—" }}</td>
            <td class="is-num">{{ pct(row.total_operating_fee_pct, 4) }}</td>
            <td class="is-num">{{ fmt(row.peer_return_percentile, 1) }}</td>
          </tr>
        </tbody>
      </table>
      <p
        v-for="row in matrix.rows.filter(r => r.reason)"
        :key="'note-' + row.fund_code"
        class="rev__miss"
      >
        {{ row.fund_code }}：{{ row.reason }}
      </p>
    </template>
    <template v-else>
      <p class="rev__mini">无在管基金候选，矩阵留空。</p>
      <p class="rev__miss">{{ missingReason(matrix) }}</p>
    </template>
    <p class="rev__src">
      来源：{{ matrix?.basis || "P6-2 事实层 · 在管基金矩阵" }}
    </p>
  </section>

  <section class="rev__card" data-evidence="say_do_verdicts">
    <div class="rev__head">
      <h3>⑩ 言行一致性判定表</h3>
      <span class="rev__cov" :class="covClass(verdicts)">{{
        covLabel(verdicts)
      }}</span>
    </div>
    <template v-if="verdicts?.available && verdicts.rows?.length">
      <p class="rev__mini">
        逐条判定 {{ verdicts.rows.length }} 条季报原文锚点：已验证 / 部分成立 /
        报告有数字正文未解释 / 未验证；判定来自确定性规则，引句原文随行可回溯。
      </p>
      <table class="rev__table">
        <thead>
          <tr>
            <th>行业 / 节点</th>
            <th>判定</th>
            <th>依据</th>
            <th>原文引句</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, idx) in verdicts.rows" :key="idx">
            <td>{{ row.industry || row.node_type || "—" }}</td>
            <td>{{ row.verdict || "未验证" }}</td>
            <td>{{ row.reason || "—" }}</td>
            <td>{{ (row.quote || "").slice(0, 160) }}</td>
          </tr>
        </tbody>
      </table>
    </template>
    <template v-else>
      <p class="rev__mini">无季报原文对账快照，不臆造判定。</p>
      <p class="rev__miss">{{ missingReason(verdicts) }}</p>
    </template>
    <p class="rev__src">
      来源：{{ verdicts?.basis || "P6-2 事实层 · manager_say_do_cache" }}
    </p>
  </section>

  <section class="rev__card" data-evidence="holding_layers">
    <div class="rev__head">
      <h3>⑪ 持仓分层与交易纪律</h3>
      <span class="rev__cov" :class="covClass(layers)">{{
        covLabel(layers)
      }}</span>
    </div>
    <template v-if="layers?.available">
      <p class="rev__mini">
        有效持仓与疑似打新碎股按披露占比区分；估值与兑现盈亏率无源留空。
      </p>
      <table class="rev__table">
        <thead>
          <tr>
            <th>项目</th>
            <th class="is-num">数值</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in layerRows" :key="row.label">
            <td>{{ row.label }}</td>
            <td class="is-num">{{ row.value }}</td>
          </tr>
        </tbody>
      </table>
      <p class="rev__miss">
        {{
          layers.fragments?.length
            ? "疑似碎股：" +
              layers.fragments
                .map(f => f.stock_name || f.stock_code || "—")
                .join("、")
            : "最新披露无占净值比低于阈值的疑似碎股。"
        }}
      </p>
      <p v-if="layers.unavailable_reason" class="rev__miss">
        {{ layers.unavailable_reason }}
      </p>
    </template>
    <template v-else>
      <p class="rev__mini">最新报告期无持仓明细，保持空白。</p>
      <p class="rev__miss">{{ missingReason(layers) }}</p>
    </template>
    <p class="rev__src">
      来源：{{ layers?.basis || "P6-2 事实层 · fund_holdings / 定期报告 §7.3" }}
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
  EvidenceHoldingLayers,
  EvidenceProductMatrix,
  EvidenceSayDoVerdicts
} from "@/api/products/managerEvidence";

defineOptions({ name: "ReportEvidenceDeep" });

const props = defineProps<{
  matrix?: EvidenceProductMatrix;
  verdicts?: EvidenceSayDoVerdicts;
  layers?: EvidenceHoldingLayers;
}>();

const matrix = computed(() => props.matrix);
const verdicts = computed(() => props.verdicts);
const layers = computed(() => props.layers);
const layerRows = computed(() => {
  const l = layers.value;
  if (!l?.available) return [];
  return [
    { label: "报告期", value: l.period || "—" },
    { label: "有效持仓数", value: l.effective_count ?? "—" },
    { label: "疑似打新碎股数", value: l.fragment_count ?? "—" },
    { label: "买卖与期末持仓加权 PB", value: l.weighted_pb ?? "—" },
    { label: "卖出兑现盈亏率", value: pct(l.sell_realized_pnl_rate) },
    { label: "年化单边换手", value: pct(l.annualized_side_turnover_pct) },
    { label: "买卖估值单调性", value: l.valuation_monotonicity || "—" }
  ];
});
</script>

<style lang="scss" src="./reportEvidence.scss"></style>
