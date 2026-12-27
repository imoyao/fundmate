<!--
  RoadSubjectSelect · 「记到」标的搜索选择器（增加线索 / 记一次复盘共用）

  - 标签「记到」钉死不换行（`white-space: nowrap; flex: none`），修复原实现里
    标签被 el-select 挤成竖排两字的问题；
  - `filterable` + 自定义 filter：搜名称 / 代码 / 类型都能命中；
  - 每个候选项明确标出类型（基金 / 基金经理 / 股票 / 可转债 / 指数 / 投顾组合），
    不再只给一个光秃秃的名字。
-->
<template>
  <div class="subject-select">
    <span class="subject-select__label">记到</span>
    <el-select
      class="subject-select__control"
      :model-value="modelValue"
      filterable
      :filter-method="onFilter"
      placeholder="搜索名称或代码"
      :disabled="disabled"
      @update:model-value="emit('update:modelValue', String($event))"
      @visible-change="onVisibleChange"
    >
      <el-option
        v-for="option in filteredOptions"
        :key="option.key"
        :label="option.label"
        :value="option.key"
      >
        <div class="subject-select__option">
          <span class="subject-select__name">{{ option.label }}</span>
          <span v-if="option.type" class="subject-select__type">{{
            option.type
          }}</span>
          <span class="subject-select__code">{{ option.key }}</span>
        </div>
      </el-option>
    </el-select>
    <span v-if="currentType" class="subject-select__current-type">{{
      currentType
    }}</span>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";

export interface SubjectOption {
  key: string;
  label: string;
  /** 中文类型标签：基金 / 基金经理 / 股票 / 可转债 / 指数 / 投顾组合 */
  type?: string;
}

defineOptions({ name: "RoadSubjectSelect" });

const props = withDefaults(
  defineProps<{
    modelValue: string;
    options: SubjectOption[];
    disabled?: boolean;
  }>(),
  { disabled: false }
);

const emit = defineEmits<{
  "update:modelValue": [value: string];
}>();

const keyword = ref("");

const filteredOptions = computed(() => {
  const q = keyword.value.trim().toLowerCase();
  if (!q) return props.options;
  return props.options.filter(
    o =>
      o.label.toLowerCase().includes(q) ||
      o.key.toLowerCase().includes(q) ||
      (o.type || "").toLowerCase().includes(q)
  );
});

const currentType = computed(
  () => props.options.find(o => o.key === props.modelValue)?.type || ""
);

function onFilter(value: string) {
  keyword.value = value;
}

function onVisibleChange(visible: boolean) {
  if (!visible) keyword.value = "";
}
</script>

<style scoped>
.subject-select {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  width: 100%;
  min-width: 0;
}

.subject-select__label {
  flex: none;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-secondary);
  white-space: nowrap;
}

.subject-select__control {
  flex: 1;
  min-width: 0;
}

.subject-select__control :deep(.el-select__wrapper) {
  min-height: 36px;
  border-radius: var(--radius-sm);
}

.subject-select__option {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  width: 100%;
  min-width: 0;
}

.subject-select__name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.subject-select__type {
  flex: none;
  padding: 1px 7px;
  font-size: var(--text-label);
  color: var(--brand-ink);
  white-space: nowrap;
  background: var(--brand-100);
  border-radius: var(--radius-pill);
}

.subject-select__code {
  flex: none;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
  white-space: nowrap;
}

.subject-select__current-type {
  flex: none;
  padding: 2px 8px;
  font-size: var(--text-label);
  color: var(--brand-ink);
  white-space: nowrap;
  background: var(--brand-100);
  border-radius: var(--radius-pill);
}
</style>
