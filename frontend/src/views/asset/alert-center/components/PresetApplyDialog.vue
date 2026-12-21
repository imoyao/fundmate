<!--
  套用预设模板（2026-12-19）：股票类 / 混合类 / 债券类三套默认阈值，一键批量套到多只标的；
  套用前可直接修改阈值（不改内置默认），套用后仍可在各标的的编辑器里改个别值。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import type {
  WatchlistAlertOverviewRow,
  WatchlistAlertQuota
} from "@/api/watchlistAlerts";
import BatchTargetPicker from "@/components/BatchTargetPicker/index.vue";
import type { BatchTargetOption } from "@/components/BatchTargetPicker/types";
import {
  ALERT_PRESET_ORDER,
  ALERT_TYPE_LABELS,
  presetCategoryLabel,
  presetNewRuleCount,
  presetPreselectedIds,
  presetRulesValid,
  presetRuleSummary,
  presetTemplateOf,
  resolvePresetCategory,
  selectableLimit,
  type AlertPresetCategory,
  type AlertPresetRule
} from "../alertCenterModel";

defineOptions({ name: "PresetApplyDialog" });

const props = defineProps<{
  modelValue: boolean;
  rows: WatchlistAlertOverviewRow[];
  quota: WatchlistAlertQuota | null;
  saving?: boolean;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (
    e: "confirm",
    payload: {
      category: AlertPresetCategory;
      /** 行身份 = `row.item.key`（#3854：行不再保证有数字 id） */
      keys: string[];
      rules: AlertPresetRule[];
    }
  ): void;
}>();

const visible = computed({
  get: () => props.modelValue,
  set: (v: boolean) => emit("update:modelValue", v)
});

const category = ref<AlertPresetCategory>("stock");
const pickedKeys = ref<string[]>([]);
/** 本轮可编辑的阈值副本：只在弹窗内生效，不改 ALERT_PRESET_TEMPLATES */
const draftRules = ref<AlertPresetRule[]>([]);

const options = ALERT_PRESET_ORDER.map(c => presetTemplateOf(c));
const template = computed(() => presetTemplateOf(category.value));
const draftTemplate = computed(() => ({
  ...template.value,
  rules: draftRules.value
}));
const rulesValid = computed(() => presetRulesValid(draftRules.value));
const isDirty = computed(() =>
  draftRules.value.some(
    (rule, index) => rule.threshold !== template.value.rules[index]?.threshold
  )
);

const pickerOptions = computed<BatchTargetOption[]>(() =>
  props.rows.map(row => ({
    id: row.item.key,
    symbol: row.item.symbol,
    name: row.item.name,
    assetType: row.item.asset_type,
    meta: rowQuote(row)
  }))
);

const pickerSelected = computed({
  get: () => pickedKeys.value,
  set: (next: string[]) => {
    pickedKeys.value = next;
  }
});

function resetRules(): void {
  draftRules.value = template.value.rules.map(rule => ({ ...rule }));
}

function selectCategory(next: AlertPresetCategory): void {
  category.value = next;
  resetRules();
  pickedKeys.value = presetPreselectedIds(props.rows, next);
}

function restoreRuleDefaults(): void {
  resetRules();
}

function onRuleThreshold(index: number, value: number | undefined): void {
  draftRules.value[index].threshold = value ?? 0;
}

function reset(): void {
  selectCategory(category.value);
}

watch(
  () => props.modelValue,
  open => {
    if (!open) return;
    selectCategory("stock");
  }
);

function selectAll(): void {
  pickedKeys.value = props.rows.map(row => row.item.key);
}

function clearAll(): void {
  pickedKeys.value = [];
}

const needed = computed(() =>
  presetNewRuleCount(props.rows, pickedKeys.value, draftTemplate.value)
);
const remaining = computed(() => selectableLimit(props.quota));
const shortfall = computed(() =>
  remaining.value == null ? 0 : Math.max(0, needed.value - remaining.value)
);
const canConfirm = computed(
  () => pickedKeys.value.length > 0 && shortfall.value === 0 && rulesValid.value
);

const quotaHint = computed(() => {
  if (shortfall.value > 0) {
    return `套用需新增 ${needed.value} 条规则，当前只剩 ${remaining.value} 条额度，请少选几只标的或先删除已有规则`;
  }
  if (needed.value > 0) {
    return `将新增 ${needed.value} 条规则（已有同类规则会被覆盖，不重复占额度）`;
  }
  return "只覆盖已有规则，不新增条数";
});

function rowQuote(row: WatchlistAlertOverviewRow): string {
  return `${presetCategoryLabel(resolvePresetCategory(row))} · 已设 ${row.rules.length} 条`;
}

function confirm(): void {
  if (!canConfirm.value) return;
  emit("confirm", {
    category: category.value,
    keys: [...pickedKeys.value],
    rules: draftRules.value.map(rule => ({ ...rule }))
  });
}
</script>

<template>
  <el-dialog
    v-model="visible"
    title="套用预设模板"
    :width="'var(--dialog-width-compact)'"
    append-to-body
  >
    <p class="apd-hint">
      选一套阈值模板，可直接改数值再勾选要套用的标的；套用后仍可在各标的里修改个别值。
    </p>

    <div class="apd-templates" role="radiogroup" aria-label="预设模板分类">
      <button
        v-for="opt in options"
        :key="opt.category"
        type="button"
        role="radio"
        class="apd-tpl"
        :class="{ 'is-active': category === opt.category }"
        :aria-checked="category === opt.category"
        @click="selectCategory(opt.category)"
      >
        <span class="apd-tpl__label">{{ opt.label }}</span>
        <span class="apd-tpl__desc">{{ opt.description }}</span>
      </button>
    </div>

    <div class="apd-rule-fields">
      <label
        v-for="(rule, index) in draftRules"
        :key="rule.alertType"
        class="apd-rule"
      >
        <span class="apd-rule__label">{{
          ALERT_TYPE_LABELS[rule.alertType]
        }}</span>
        <span class="apd-rule__control">
          <el-input-number
            :model-value="rule.threshold"
            class="apd-rule__input"
            size="small"
            :controls="false"
            :precision="2"
            :min="rule.alertType === 'DRAWDOWN' ? 1 : 0.5"
            :max="rule.alertType === 'DRAWDOWN' ? 90 : 50"
            :aria-label="`${ALERT_TYPE_LABELS[rule.alertType]}阈值`"
            @update:model-value="onRuleThreshold(index, $event)"
          />
          <span class="apd-rule__unit">%</span>
        </span>
      </label>
      <el-button
        text
        size="small"
        :disabled="!isDirty"
        @click="restoreRuleDefaults"
        >恢复默认</el-button
      >
    </div>
    <p v-if="!rulesValid" class="apd-rules-error" role="alert">
      阈值必须大于 0
    </p>
    <p class="apd-rules">{{ presetRuleSummary(draftTemplate) }}</p>

    <div class="apd-tools">
      <el-button size="small" @click="selectAll">全选全部</el-button>
      <el-button size="small" @click="reset">按分类预选</el-button>
      <el-button size="small" @click="clearAll">清空</el-button>
      <span class="apd-count">已选 {{ pickedKeys.length }} 只</span>
    </div>

    <el-scrollbar max-height="280px">
      <BatchTargetPicker
        v-model="pickerSelected"
        :options="pickerOptions"
        empty-text="自选里还没有标的。"
      />
    </el-scrollbar>

    <p class="apd-quota" :class="{ 'is-blocked': shortfall > 0 }">
      {{ quotaHint }}
    </p>

    <template #footer>
      <div class="apd-foot">
        <el-button size="large" @click="visible = false">取消</el-button>
        <el-button
          type="primary"
          size="large"
          :disabled="!canConfirm"
          :loading="saving"
          @click="confirm"
        >
          套用（{{ pickedKeys.length }}）
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped lang="scss">
.apd-hint {
  margin: 0 0 var(--space-3);
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
}

.apd-templates {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-2);
}

.apd-tpl {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: var(--space-2) var(--space-compact);
  font: inherit;
  text-align: left;
  cursor: pointer;
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.apd-tpl.is-active {
  background-color: var(--brand-100);
  border-color: var(--brand-400);
}

.apd-tpl:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}

.apd-tpl__label {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.apd-tpl__desc {
  font-size: var(--text-label);
  line-height: 1.4;
  color: var(--text-secondary);
}

.apd-rule-fields {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-2);
  align-items: end;
  margin-top: var(--space-3);
}

.apd-rule {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.apd-rule__label {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.apd-rule__control {
  display: flex;
  gap: 2px;
  align-items: center;
}

.apd-rule__input {
  width: 100%;
}

.apd-rule__unit {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.apd-rules-error {
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  color: var(--color-danger-ink);
}

.apd-rules {
  margin: var(--space-2) 0 var(--space-3);
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.apd-tools {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-2);
}

.apd-count {
  margin-left: auto;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.apd-quota {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

.apd-quota.is-blocked {
  color: var(--color-warning-ink, var(--text-primary));
}

.apd-foot {
  display: flex;
  gap: var(--space-2);
  justify-content: flex-end;
}
</style>
