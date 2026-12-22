<!--
  单只标的的规则编辑器（源 CNB #1684；2026-12-19 增单日涨幅与持有收益率步进；
  2026-12-22 源 CNB #1877 起字段呈现抽到 `AlertRuleFields`，本组件只保留
  「用 `useAlertRuleEditor` 组表单 → 渲染字段 → 转发保存」三件事）。

  字段、标签、步进与校验**只有一份**（`AlertRuleFields` + `useAlertRuleEditor`），
  自选速览抽屉的提醒区块也渲染同一份字段组件（此前三处各写一套、字段还漂了）。
-->
<script setup lang="ts">
import type { WatchlistAlertOverviewRow } from "@/api/watchlistAlerts";
import { useAlertRuleEditor } from "../composables/useAlertRuleEditor";
import AlertRuleFields from "./AlertRuleFields.vue";
import type { AlertRuleDraft } from "../alertCenterModel";

defineOptions({ name: "AlertRuleEditor" });

const props = withDefaults(
  defineProps<{
    row: WatchlistAlertOverviewRow;
    saving?: boolean;
  }>(),
  { saving: false }
);

const emit = defineEmits<{
  (e: "save", payload: AlertRuleDraft[]): void;
}>();

const {
  form,
  priceMeta,
  windowDays,
  hasHolding,
  hints,
  latestText,
  holdingText,
  buildDrafts
} = useAlertRuleEditor(() => props.row);

function save() {
  const drafts = buildDrafts();
  if (drafts) emit("save", drafts);
}
</script>

<template>
  <AlertRuleFields
    v-model:form="form"
    :hints="hints"
    :price-meta="priceMeta"
    :window-days="windowDays"
    :has-holding="hasHolding"
    :latest-text="latestText"
    :holding-text="holdingText"
    :saving="saving"
    @save="save"
  />
</template>
