<!--
  单只标的的规则编辑器（源 CNB #1684；2026-12-19 增单日涨幅与持有收益率步进；
  2026-12-22 源 CNB #1877 起字段呈现抽到 `AlertRuleFields`，本组件只保留
  「用 `useAlertRuleEditor` 组表单 → 渲染字段 → 转发保存」三件事）。

  字段、标签、步进与校验**只有一份**（`AlertRuleFields` + `useAlertRuleEditor`），
  自选速览抽屉的提醒区块也渲染同一份字段组件（此前三处各写一套、字段还漂了）。

  2026-12-22：保存按钮加脏门禁——抽屉里什么都没改也能点「保存提醒」，
  点下去等于把当前生效口径原样重发一遍（还会清掉到价线的触发记录），
  用户完全看不出发生了什么。`dirty` 由 composable 按表单基线判定。
-->
<script setup lang="ts">
import { computed } from "vue";
import type {
  WatchlistAlertOverviewRow,
  WatchlistAlertType
} from "@/api/watchlistAlerts";
import { useAlertRuleEditor } from "../composables/useAlertRuleEditor";
import type { AlertRulePrefill } from "../composables/useAlertRuleEditor";
import AlertRuleFields from "./AlertRuleFields.vue";
import type { AlertRuleDraft } from "../alertCenterModel";

defineOptions({ name: "AlertRuleEditor" });

const props = withDefaults(
  defineProps<{
    row: WatchlistAlertOverviewRow;
    saving?: boolean;
    /** 抽屉头已写现价时传 false，避免同一句「现价 …」在正文里再说一遍 */
    showQuote?: boolean;
    /** 允许在字段行尾删除该类型的自有规则（详情页抽屉；提醒中心卡片已有动作） */
    manageable?: boolean;
    /** 详情页快捷标签预填：打开时把对应字段启用并设为该阈值 */
    prefill?: AlertRulePrefill | null;
  }>(),
  { saving: false, showQuote: true, manageable: false, prefill: null }
);

const emit = defineEmits<{
  (e: "save", payload: AlertRuleDraft[]): void;
  (e: "delete-type", alertType: WatchlistAlertType): void;
}>();

/** 已有自有规则的类型（含停用）：决定哪几行显示「删除」 */
const ownTypes = computed(() => props.row.rules.map(rule => rule.alert_type));

const {
  form,
  dirty,
  priceMeta,
  windowDays,
  hasHolding,
  hints,
  latestText,
  holdingText,
  buildDrafts
} = useAlertRuleEditor(
  () => props.row,
  () => props.prefill
);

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
    :show-quote="showQuote"
    :saving="saving"
    :save-disabled="!dirty"
    :manageable="manageable"
    :own-types="ownTypes"
    @save="save"
    @delete-type="emit('delete-type', $event)"
  />
</template>
