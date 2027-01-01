<!--
  对比页标的槽位行（#1969 / design §10.3）：色点 + 名称 + 代码/公司 + 移除，
  末尾为「+ 添加标的」按钮（点击打开页内搜索弹层，不再跳自选）。

  槽位只做展示与移除：添加 / 搜索由 CompareAddDialog 负责，避免两处各写一套搜索。
  经理品类后端不下发内部 mgr_code（code 恒为 null），type_label 承载基金公司：
  此时公司并入姓名同一行（.compare-slot__type，400 字重）作同名消歧，不再另起一行；
  有 code 的品类（基金 / 指数）代码必须完整可读，仍占第二行（.compare-slot__meta）。
-->
<template>
  <div class="compare-slots">
    <div
      v-for="(col, i) in columns"
      :key="col.key"
      class="compare-slot"
      :class="{ 'compare-slot--inline': !col.code }"
    >
      <div class="compare-slot__top">
        <i
          class="compare-slot__dot"
          :style="{ backgroundColor: `var(${dotToken(i)})` }"
          aria-hidden="true"
        />
        <span class="compare-slot__name" :title="col.name">
          {{ col.name }}
        </span>
        <span
          v-if="!col.code && col.type_label"
          class="compare-slot__type"
          :title="col.type_label"
        >
          · {{ col.type_label }}
        </span>
        <button
          type="button"
          class="compare-slot__remove"
          :aria-label="`移出 ${col.name}`"
          @click="emit('remove', col.key)"
        >
          <IconifyIconOffline icon="ep:close" />
        </button>
      </div>
      <div v-if="col.code" class="compare-slot__meta">
        <span>{{ col.code }}</span>
        <span v-if="col.type_label">· {{ col.type_label }}</span>
      </div>
    </div>
    <button
      v-if="columns.length < limit"
      type="button"
      class="compare-slot compare-slot--add"
      @click="emit('add')"
    >
      <IconifyIconOffline icon="ep:plus" />
      添加标的
    </button>
  </div>
</template>

<script setup lang="ts">
import { Icon as IconifyIconOffline } from "@iconify/vue";
import type { CompareColumn } from "@/api/products/compare";
import { COMPARE_DOT_TOKENS } from "@/composables/compareBasket";

defineOptions({ name: "CompareSlots" });

defineProps<{
  columns: CompareColumn[];
  limit: number;
}>();

const emit = defineEmits<{
  (e: "remove", key: string): void;
  (e: "add"): void;
}>();

function dotToken(index: number) {
  return COMPARE_DOT_TOKENS[index % COMPARE_DOT_TOKENS.length];
}
</script>

<style scoped>
.compare-slots {
  display: grid;
  grid-auto-columns: minmax(160px, 1fr);
  grid-auto-flow: column;
  gap: var(--space-2);
  overflow-x: auto;
}

.compare-slot {
  min-width: 0;
  padding: var(--space-2);
  background-color: var(--bg-subtle);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.compare-slot__top {
  display: flex;
  gap: var(--space-1);
  align-items: center;
}

.compare-slot__dot {
  flex: none;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.compare-slot__name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-primary);
  white-space: nowrap;
}

/* 经理品类（无 code）：姓名先保住，挤压时由同行公司先缩 */
.compare-slot--inline .compare-slot__name {
  flex: 0 0 auto;
  max-width: 65%;
}

/* 同行公司附注：500 姓名 / 400 公司 是字体子集（400/500/600/700）内唯一可用的层级差，
   字色 --text-tertiary-ink 在 --bg-subtle 上 4.83:1（AA 余量仅 0.33），不可再降色或叠 opacity */
.compare-slot__type {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-tertiary-ink);
  white-space: nowrap;
}

.compare-slot__remove {
  display: inline-flex;
  align-items: center;
  padding: 0;
  margin-left: auto;
  color: var(--text-tertiary-ink);
  cursor: pointer;
  background: none;
  border: none;
  transition: color 150ms ease;
}

.compare-slot__remove:hover {
  color: var(--brand-700);
}

.compare-slot__meta {
  display: flex;
  gap: var(--space-1);
  padding-left: 14px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.compare-slot--add {
  display: flex;
  gap: var(--space-1);
  align-items: center;
  justify-content: center;
  color: var(--text-secondary);
  cursor: pointer;
  background-color: transparent;
  border-color: var(--border-default);
  border-style: dashed;
  transition:
    color 150ms ease,
    border-color 150ms ease,
    background-color 150ms ease;
}

.compare-slot--add:hover {
  color: var(--brand-700);
  background-color: var(--brand-100);
  border-color: var(--brand-400);
}

.compare-slot__remove:focus-visible,
.compare-slot--add:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
</style>
