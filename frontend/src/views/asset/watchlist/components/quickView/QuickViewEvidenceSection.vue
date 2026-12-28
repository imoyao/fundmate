<script setup lang="ts">
import { computed } from "vue";
import { useRouter } from "vue-router";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import type { WatchlistItem } from "@/api/types";
import { evidenceOf, resolveReportMgrCode } from "../../evidenceAlignment";

/**
 * 速览抽屉「持有人与利益事实」（P6-3 #4196）：与自选行证据列、基金详情页同源。
 * 仅展示定期报告披露的客观事实，不评价利益是否一致、不引入买卖口吻。
 */
const props = defineProps<{ item: WatchlistItem }>();
const router = useRouter();

const evidence = computed(() => evidenceOf(props.item));
const mgrCode = computed(() => resolveReportMgrCode(props.item));

const facts = computed(() => {
  const ev = evidence.value;
  if (!ev) return [];
  const num = (v: number | null | undefined, suffix = "%") =>
    v === null || v === undefined || !Number.isFinite(v)
      ? "—"
      : `${v.toFixed(2)}${suffix}`;
  return [
    {
      label: "机构占比",
      value: num(ev.institution_ratio),
      note: ev.period || undefined
    },
    {
      label: "经理自持区间",
      value: ev.manager_holding_range || "未披露",
      note: ev.alignment_basis
    },
    {
      label: "资金加权差（百分点）",
      value: num(ev.weighted_minus_time_pp, " 个百分点"),
      note: ev.weighted_gap_reason || "资金加权近似 − 时间加权，非账户 XIRR"
    },
    { label: "盈利投资者占比", value: num(ev.profitable_investor_ratio) },
    {
      label: "证据完备度",
      value: `${ev.evidence_completeness.covered} / ${ev.evidence_completeness.total}`,
      note: ev.evidence_completeness.missing.length
        ? `未披露：${ev.evidence_completeness.missing.join(" / ")}`
        : "仅表示数据覆盖，非投资评分"
    }
  ];
});

function openReport() {
  if (!mgrCode.value) return;
  router.push({ name: "ManagerReport", params: { mgrCode: mgrCode.value } });
}
</script>

<template>
  <DrawerSection v-if="evidence" title="持有人与利益事实">
    <div class="pd-partition">
      <dl class="pd-facts">
        <div v-for="fact in facts" :key="fact.label" class="pd-fact">
          <dt class="pd-fact__label">{{ fact.label }}</dt>
          <dd class="pd-fact__value">{{ fact.value }}</dd>
          <dd v-if="fact.note" class="pd-fact__note">{{ fact.note }}</dd>
        </div>
      </dl>
      <button
        v-if="mgrCode"
        type="button"
        class="quick-evidence__report-link"
        @click="openReport"
      >
        查看经理研究报告
      </button>
    </div>
  </DrawerSection>
</template>

<style scoped>
.quick-evidence__report-link {
  margin-top: var(--space-2);
  padding: 0;
  border: 0;
  background: none;
  font-size: var(--text-label);
  color: var(--brand-700);
  cursor: pointer;
}

.quick-evidence__report-link:hover {
  text-decoration: underline;
}
</style>
