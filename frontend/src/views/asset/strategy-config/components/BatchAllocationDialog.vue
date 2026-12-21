<!--
  批量设置目标配比：选中多只标的，按等权 / 当前市值归一生成目标，也可逐只微调。
  结果只写回卡片编辑态，仍需点卡片上的「保存」才落库（与逐行编辑同一语义）。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import BatchTargetPicker from "@/components/BatchTargetPicker/index.vue";
import type { BatchTargetOption } from "@/components/BatchTargetPicker/types";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import { getTypeLabel } from "@/constants/assetType";
import type { AllocationData } from "@/api/strategyEngine";
import {
  buildCurrentWeightTargets,
  buildEqualTargets,
  formatPct,
  type BatchFillMode,
  type EditRow
} from "./allocationTargetModel";

defineOptions({ name: "BatchAllocationDialog" });

const props = defineProps<{
  modelValue: boolean;
  rows: EditRow[];
  data: AllocationData | null;
}>();

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
  apply: [targets: Record<string, number>];
}>();

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit("update:modelValue", value)
});

const modeOptions = [
  { label: "等权分配", value: "equal" as const },
  { label: "按市值归一", value: "current" as const },
  { label: "自定义", value: "custom" as const }
];

const picked = ref<string[]>([]);
const mode = ref<BatchFillMode>("equal");
const targets = ref<Record<string, number>>({});

const assetTypeBySymbol = computed(
  () =>
    new Map(
      (props.data?.items ?? []).map(item => [
        item.symbol,
        item.asset_type ?? ""
      ])
    )
);
const weightBySymbol = computed(
  () =>
    new Map(
      (props.data?.items ?? []).map(item => [item.symbol, item.weight_pct])
    )
);

const pickerOptions = computed<BatchTargetOption[]>(() =>
  props.rows.map(row => ({
    id: row.symbol,
    symbol: row.symbol,
    name: row.name,
    assetType: assetTypeBySymbol.value.get(row.symbol) ?? "",
    meta: `当前 ${formatPct(weightBySymbol.value.get(row.symbol))}%`
  }))
);

const pickedRows = computed(() =>
  props.rows.filter(row => picked.value.includes(row.symbol))
);

const targetSum = computed(() =>
  picked.value.reduce((sum, symbol) => sum + (targets.value[symbol] ?? 0), 0)
);

const canApply = computed(
  () =>
    picked.value.length > 0 &&
    picked.value.every(symbol => {
      const value = targets.value[symbol];
      return typeof value === "number" && Number.isFinite(value) && value >= 0;
    })
);

function syncTargetsForPicked(symbols: string[]): void {
  const next: Record<string, number> = {};
  for (const symbol of symbols) {
    if (Object.prototype.hasOwnProperty.call(targets.value, symbol)) {
      next[symbol] = targets.value[symbol];
      continue;
    }
    const row = props.rows.find(item => item.symbol === symbol);
    next[symbol] = row?.target ?? 0;
  }
  targets.value = next;
}

function fillByMode(nextMode: BatchFillMode): void {
  mode.value = nextMode;
  if (!picked.value.length) {
    targets.value = {};
    return;
  }
  if (nextMode === "custom") {
    syncTargetsForPicked(picked.value);
    return;
  }
  targets.value =
    nextMode === "equal"
      ? buildEqualTargets(picked.value)
      : buildCurrentWeightTargets(props.data?.items ?? [], picked.value);
}

function onModeChange(nextMode: BatchFillMode): void {
  fillByMode(nextMode);
}

function onPickedChange(next: string[]): void {
  picked.value = next;
  if (mode.value === "custom") {
    syncTargetsForPicked(next);
    return;
  }
  fillByMode(mode.value);
}

function selectAll(): void {
  onPickedChange(props.rows.map(row => row.symbol));
}

function clearAll(): void {
  onPickedChange([]);
}

function onTargetInput(symbol: string, value: number | undefined): void {
  mode.value = "custom";
  targets.value = { ...targets.value, [symbol]: value ?? 0 };
}

function confirm(): void {
  if (!canApply.value) return;
  emit(
    "apply",
    Object.fromEntries(
      picked.value.map(symbol => [symbol, targets.value[symbol] ?? 0])
    )
  );
  visible.value = false;
}

watch(
  () => props.modelValue,
  open => {
    if (!open) return;
    picked.value = props.rows.map(row => row.symbol);
    targets.value = {};
    fillByMode("equal");
  }
);
</script>

<template>
  <el-dialog
    v-model="visible"
    title="批量设置目标配比"
    :width="'var(--dialog-width-form)'"
    append-to-body
  >
    <p class="bad-hint">
      勾选标的并选择填充方式，生成的目标占比可逐只微调；点「应用到配比」后仍需在卡片上保存。
    </p>

    <div class="bad-head">
      <span class="bad-head__title">选择标的</span>
      <div class="bad-head__tools">
        <el-button size="small" @click="selectAll">全选</el-button>
        <el-button size="small" @click="clearAll">清空</el-button>
        <span class="bad-count">已选 {{ picked.length }} 只</span>
      </div>
    </div>

    <el-scrollbar max-height="220px">
      <BatchTargetPicker
        :model-value="picked"
        :options="pickerOptions"
        empty-text="当前编辑列表里还没有标的。"
        @update:model-value="onPickedChange"
      />
    </el-scrollbar>

    <div class="bad-mode">
      <span class="bad-mode__label">填充方式</span>
      <SegmentedControl
        v-model="mode"
        :options="modeOptions"
        aria-label="批量填充方式"
        @change="onModeChange"
      />
    </div>

    <div v-if="pickedRows.length" class="bad-preview">
      <div class="bad-preview__head">
        <span>目标占比（可微调）</span>
        <span
          class="bad-preview__sum"
          :class="{ 'is-off': Math.abs(targetSum - 100) > 0.005 }"
          >合计 {{ formatPct(targetSum) }}%</span
        >
      </div>
      <div v-for="row in pickedRows" :key="row.symbol" class="bad-preview__row">
        <ProductDisplay
          compact
          :name="row.name"
          :symbol="row.symbol"
          :type-label="getTypeLabel(assetTypeBySymbol.get(row.symbol) || '')"
        />
        <span class="bad-preview__control">
          <el-input-number
            :model-value="targets[row.symbol] ?? 0"
            class="bad-preview__input"
            size="small"
            :controls="false"
            :precision="2"
            :min="0"
            :max="100"
            :aria-label="`${row.name} 的目标占比`"
            @update:model-value="onTargetInput(row.symbol, $event)"
          />
          <span class="bad-preview__unit">%</span>
        </span>
      </div>
      <p class="bad-footnote">合计不要求恰好 100%，与目标配比表口径一致。</p>
    </div>
    <p v-else class="bad-empty">先勾选至少一只标的。</p>

    <template #footer>
      <div class="bad-foot">
        <el-button size="large" @click="visible = false">取消</el-button>
        <el-button
          type="primary"
          size="large"
          :disabled="!canApply"
          @click="confirm"
        >
          应用到配比（{{ picked.length }}）
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped lang="scss">
.bad-hint {
  margin: 0 0 var(--space-3);
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
}

.bad-head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--space-2);
}

.bad-head__title {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.bad-head__tools {
  display: flex;
  gap: var(--space-2);
  align-items: center;
}

.bad-count {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.bad-mode {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-top: var(--space-3);
}

.bad-mode__label {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.bad-preview {
  margin-top: var(--space-3);
  border-top: 1px solid var(--border-light);
}

.bad-preview__head {
  display: flex;
  justify-content: space-between;
  padding: var(--space-2) 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.bad-preview__sum {
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--brand-ink);

  &.is-off {
    color: var(--color-warning-ink);
  }
}

.bad-preview__row {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  padding: var(--space-2) 0;
  border-bottom: 1px solid var(--border-light);

  :deep(.product-cell) {
    min-width: 0;
  }
}

.bad-preview__control {
  display: flex;
  flex-shrink: 0;
  gap: 2px;
  align-items: center;
}

.bad-preview__input {
  width: 96px;
}

.bad-preview__unit {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.bad-footnote,
.bad-empty {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.bad-foot {
  display: flex;
  gap: var(--space-2);
  justify-content: flex-end;
}
</style>
