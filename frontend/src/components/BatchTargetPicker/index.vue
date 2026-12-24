<!--
  批量设置用的标的勾选列表（提醒模板套用 / 目标配比批量填充共用）。
  行内容统一走 ProductDisplay，避免两页各自拼一套名称 + 编码的展示。
  可点元素用 <button>（可访问性守卫要求键盘路径），选中态用 aria-pressed。
-->
<script setup lang="ts">
import { computed } from "vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import { getTypeLabel } from "@/constants/assetType";
import type { BatchTargetOption } from "./types";

defineOptions({ name: "BatchTargetPicker" });

const props = withDefaults(
  defineProps<{
    modelValue: string[];
    options: BatchTargetOption[];
    emptyText?: string;
  }>(),
  { emptyText: "暂无可选标的" }
);

const emit = defineEmits<{
  "update:modelValue": [value: string[]];
}>();

const pickedSet = computed(() => new Set(props.modelValue));

function toggle(id: string): void {
  if (pickedSet.value.has(id)) {
    emit(
      "update:modelValue",
      props.modelValue.filter(item => item !== id)
    );
    return;
  }
  emit("update:modelValue", [...props.modelValue, id]);
}
</script>

<template>
  <p v-if="!options.length" class="btp-empty">{{ emptyText }}</p>
  <ul v-else class="btp-list">
    <li v-for="opt in options" :key="opt.id">
      <button
        type="button"
        class="btp-row"
        :class="{ 'is-picked': pickedSet.has(opt.id) }"
        :aria-pressed="pickedSet.has(opt.id)"
        @click="toggle(opt.id)"
      >
        <span class="btp-row__check" aria-hidden="true">
          <IconifyIconOffline v-if="pickedSet.has(opt.id)" icon="ep:check" />
        </span>
        <span class="btp-row__main">
          <ProductDisplay
            compact
            :name="opt.name || opt.symbol"
            :symbol="opt.symbol"
            :type-label="getTypeLabel(opt.assetType || '')"
          />
        </span>
        <span v-if="opt.meta" class="btp-row__meta">{{ opt.meta }}</span>
      </button>
    </li>
  </ul>
</template>

<style scoped lang="scss">
.btp-empty {
  margin: var(--space-3) 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.btp-list {
  padding: 0;
  margin: 0;
  list-style: none;
}

.btp-row {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  width: 100%;
  padding: var(--space-2) var(--space-compact);
  font: inherit;
  text-align: left;
  cursor: pointer;
  background-color: transparent;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  transition:
    background-color 200ms ease,
    border-color 200ms ease;

  &:hover {
    background-color: var(--bg-hover);
  }

  &.is-picked {
    background-color: var(--brand-100);
    border-color: var(--brand-400);
  }

  &:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
}

.btp-row__check {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  font-size: var(--text-label);
  color: var(--brand-ink);
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-xs);

  .btp-row.is-picked & {
    border-color: var(--brand-500);
  }
}

.btp-row__main {
  display: flex;
  flex: 1;
  min-width: 0;

  :deep(.product-cell) {
    width: 100%;
    min-width: 0;
  }
}

.btp-row__meta {
  flex-shrink: 0;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}
</style>
