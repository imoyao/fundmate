<!--
  P4 证据核对页 ③④ 两块（#4177 → P5-2 #4181 补源）：持有人结构 + 财务利润与费用。
  有源时按定期报告口径列示；无源时显式留空 + reason，不填 0、不估算；
  利润表、本期实际计提与年化费率快照分口径列示，不混用。
-->
<template>
  <section class="rev__card" data-evidence="holder_structure">
    <div class="rev__head">
      <h3>③ 持有人结构</h3>
      <span class="rev__cov" :class="covClass(holder)">{{
        covLabel(holder)
      }}</span>
    </div>
    <p v-if="holder?.available" class="rev__mini">
      {{ holder.period || "—" }}
      定期报告持有人结构；基金经理自持仅按万份区间披露，不折算占比。
    </p>
    <table v-if="holder?.available" class="rev__table">
      <thead>
        <tr>
          <th>持有人类型</th>
          <th class="is-num">占总份额</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in hRows" :key="row.label">
          <td>{{ row.label }}</td>
          <td class="is-num">{{ row.value }}</td>
        </tr>
      </tbody>
    </table>
    <p v-if="holder?.available" class="rev__miss">
      {{ holder.manager_holding_reason || holder.reason }}
    </p>
    <template v-else>
      <p class="rev__mini">
        本地无半年报 / 年报持有人结构数据源，全部字段留空。
      </p>
      <p class="rev__miss">
        机构占比 / 个人占比 / 经理自持 / 内部员工持有：均为空。
      </p>
      <p class="rev__miss">{{ missingReason(holder) }}</p>
    </template>
    <p class="rev__src">
      来源：{{ sourceText(holder?.basis, "本地定期报告持有人结构") }}
    </p>
  </section>

  <section class="rev__card" data-evidence="profit_fees">
    <div class="rev__head">
      <h3>④ 财务利润与费用</h3>
      <span class="rev__cov" :class="covClass(profit)">{{
        covLabel(profit)
      }}</span>
    </div>
    <p v-if="profit?.actual_fees" class="rev__mini">
      {{ profit.period || "—" }}
      定期报告利润表；利润表、本期实际计提与年化费率快照分口径列示。
    </p>
    <table v-if="profit?.actual_fees" class="rev__table">
      <thead>
        <tr>
          <th>科目</th>
          <th>口径</th>
          <th class="is-num">数值</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in pRows" :key="row.group + row.label">
          <td>{{ row.label }}</td>
          <td>{{ row.group }}</td>
          <td class="is-num">{{ row.value }}</td>
        </tr>
      </tbody>
    </table>
    <p v-if="profit?.actual_fees && profit.reason" class="rev__miss">
      {{ profit.reason }}
    </p>
    <template v-else>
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
          <tr v-for="row in fRows" :key="row.label">
            <td>{{ row.label }}</td>
            <td class="is-num">{{ row.value }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="rev__miss">{{ missingReason(profit) }}</p>
    </template>
    <p class="rev__src">
      来源：{{ sourceText(profit?.basis, "本地定期报告利润与费用") }}
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import {
  covClass,
  covLabel,
  feeSnapshotRows,
  holderRows,
  missingReason,
  profitRows,
  sourceText
} from "../composables/useManagerReportEvidence";
import type {
  EvidenceHolderStructure,
  EvidenceProfitFees
} from "@/api/products/managerDeep";

defineOptions({ name: "ReportHolderProfit" });

const props = defineProps<{
  holder?: EvidenceHolderStructure;
  profit?: EvidenceProfitFees;
}>();

const holder = computed(() => props.holder);
const profit = computed(() => props.profit);
const hRows = computed(() => holderRows(holder.value));
const pRows = computed(() => profitRows(profit.value));
const fRows = computed(() => feeSnapshotRows(profit.value));
</script>

<style lang="scss" src="./reportEvidence.scss"></style>
