<!--
  套用预设模板（2026-12-19；源 CNB #1877 改只读 + 只补空缺；2026-12-22 改宽版双栏）：

  - **模板阈值只读**：此前把阈值输入框做成可编辑的，但改完并不落盘（`draftRules` 是弹窗
    内临时副本，每次打开重置）——一个「看起来能改」的假控件。按 owner 口径先砍成只读；
    要逐只改阈值去该标的的规则编辑器里改。阈值自定义（云端记住「我的模板」）作为付费能力
    另开，不在这里留下一半。
  - **只补空缺、不覆盖**：套用只写该标的还没有的规则类型；已有规则（含停用 / 已触发）
    一律跳过，弹窗提前告知「将跳过 N 条你自己设过的规则」（`upsertAlert` 是覆盖式写入，
    会把用户自设的阈值改掉并清掉触发记录）。
  - **宽版双栏**（`--dialog-width-wide`）：用户说「信息密度有点太高」。左栏是「选哪套模板
    + 这套模板写什么阈值」（决定），右栏是「套在哪些标的上（可搜、可全选）」（挑对象），
    两件事各占一栏就不必在一条竖线里上下找；底部只留一句配额/跳过预告与确认按钮。
  - 宽度走 `--dialog-width-wide` 令牌（compact 440px 装不下三张模板卡 + 阈值 +
    工具行 + 可滚列表，此前全挤在一起）。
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
  presetRuleSummary,
  presetSkippedRuleCount,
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

const options = ALERT_PRESET_ORDER.map(c => presetTemplateOf(c));
const template = computed(() => presetTemplateOf(category.value));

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

function selectCategory(next: AlertPresetCategory): void {
  category.value = next;
  pickedKeys.value = presetPreselectedIds(props.rows, next);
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
  presetNewRuleCount(props.rows, pickedKeys.value, template.value)
);
/** 已有规则（含停用 / 已触发）会被跳过——提前说清，不静默改掉用户自设的阈值 */
const skipped = computed(() =>
  presetSkippedRuleCount(props.rows, pickedKeys.value, template.value)
);
const remaining = computed(() => selectableLimit(props.quota));
const shortfall = computed(() =>
  remaining.value == null ? 0 : Math.max(0, needed.value - remaining.value)
);
const canConfirm = computed(
  () => pickedKeys.value.length > 0 && shortfall.value === 0
);

const quotaHint = computed(() => {
  if (shortfall.value > 0) {
    return `套用需新增 ${needed.value} 条规则，当前只剩 ${remaining.value} 条额度，请少选几只标的或先删除已有规则`;
  }
  const parts: string[] = [];
  if (needed.value > 0) parts.push(`将新增 ${needed.value} 条规则`);
  if (skipped.value > 0) {
    parts.push(`将跳过 ${skipped.value} 条你自己设过的规则（不覆盖）`);
  }
  return parts.length
    ? parts.join("；")
    : "所选标的的同类规则都已存在，本次不会新建或修改任何规则";
});

function rowQuote(row: WatchlistAlertOverviewRow): string {
  return `${presetCategoryLabel(resolvePresetCategory(row))} · 已设 ${row.rules.length} 条`;
}

function confirm(): void {
  if (!canConfirm.value) return;
  emit("confirm", {
    category: category.value,
    keys: [...pickedKeys.value],
    // 只读模板：直接提交内置阈值（弹窗内已不再允许改值）
    rules: template.value.rules.map(rule => ({ ...rule }))
  });
}
</script>

<template>
  <el-dialog
    v-model="visible"
    title="套用预设模板"
    :width="'var(--dialog-width-wide)'"
    append-to-body
    class="apd-dialog"
  >
    <p class="apd-hint">
      选一套模板再勾选要套用的标的：只填还没有设过的规则，你自己设过的会跳过；
      要改某只的阈值，去它的规则设置里改。
    </p>

    <div class="apd-grid">
      <section class="apd-col apd-col--left" aria-label="模板">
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

        <!-- 模板阈值**只读**（源 CNB #1877）：原先这里是可编辑输入框，但改完不落盘
             （每次打开重置），是「看起来能改」的假控件。要改值去该标的的规则编辑器里改。 -->
        <div class="apd-rule-fields">
          <div
            v-for="rule in template.rules"
            :key="rule.alertType"
            class="apd-rule"
          >
            <span class="apd-rule__label">{{
              ALERT_TYPE_LABELS[rule.alertType]
            }}</span>
            <span class="apd-rule__value">{{ rule.threshold }}%</span>
          </div>
        </div>
        <p class="apd-rules">{{ presetRuleSummary(template) }}</p>
      </section>

      <section class="apd-col apd-col--right" aria-label="要套用的标的">
        <div class="apd-tools">
          <el-button size="small" @click="selectAll">全选全部</el-button>
          <el-button size="small" @click="reset">按分类预选</el-button>
          <el-button size="small" @click="clearAll">清空</el-button>
          <span class="apd-count">已选 {{ pickedKeys.length }} 只</span>
        </div>
        <el-scrollbar max-height="320px">
          <BatchTargetPicker
            v-model="pickerSelected"
            :options="pickerOptions"
            empty-text="自选里还没有标的。"
          />
        </el-scrollbar>
      </section>
    </div>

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
@use "@/style/breakpoints" as bp;

.apd-hint {
  margin: 0 0 var(--space-3);
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
}

.apd-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.05fr);
  gap: var(--space-5);
  align-items: start;
}

.apd-col {
  min-width: 0;
}

.apd-templates {
  display: flex;
  flex-direction: column;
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

/* 窄屏（< 768px）：两栏并排会把模板卡压成一条竖线，改回上下排 */
@include bp.below("md") {
  .apd-grid {
    grid-template-columns: minmax(0, 1fr);
  }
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

/* 只读值：中性底 + 等宽数字，不做语义染色（它不是盈亏，只是会写入的阈值） */
.apd-rule__value {
  padding: 2px var(--space-2);
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
  background: var(--bg-soft);
  border-radius: var(--radius-xs);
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

.apd-col--right {
  display: flex;
  flex-direction: column;
  min-height: 0;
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
