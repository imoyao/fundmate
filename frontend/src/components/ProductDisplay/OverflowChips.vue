<!--
  OverflowChips · 自适应标签折叠（#1864）

  元信息行里「代码 + 类型 + 标签 + 入口」争抢 232px 固定列宽时的统一裁决器：
  按优先级从前往后展示，剩余空间放不下的标签折叠成 `+N`，完整列表用**可点击**
  的 popover 披露（不是 hover-only title——UX 准则 Compact Label Overflow）。
  入口项（＋标签）始终在末尾占位，不被挤出可视区。

  仅由 ProductDisplay 的 #meta 插槽使用；调用方传 chips 与 entry 即可。
-->
<script setup lang="ts">
import { computed, ref } from "vue";
import { ElPopover } from "element-plus";

import type { OverflowChip } from "./overflowChips";

const props = defineProps<{
  chips: OverflowChip[];
  /** 超出空间最多展示几个；其余折叠进 +N */
  max?: number;
}>();

const emit = defineEmits<{ (e: "chip-click", chip: OverflowChip): void }>();

const max = computed(() => props.max ?? 2);
const visible = computed(() => props.chips.slice(0, max.value));
const hidden = computed(() => props.chips.slice(max.value));
const openPopover = ref(false);

const chipStyle = (c: OverflowChip) =>
  c.color?.startsWith("#")
    ? { backgroundColor: `${c.color}1f`, borderColor: `${c.color}66` }
    : undefined;
</script>

<template>
  <span class="overflow-chips">
    <span
      v-for="chip in visible"
      :key="chip.key"
      class="overflow-chip"
      :class="{ 'is-clickable': chip.clickable }"
      :style="chipStyle(chip)"
      :title="chip.label"
      :role="chip.clickable ? 'button' : undefined"
      :tabindex="chip.clickable ? 0 : undefined"
      @click="chip.clickable && emit('chip-click', chip)"
      @keydown.enter.prevent="chip.clickable && emit('chip-click', chip)"
      @keydown.space.prevent="chip.clickable && emit('chip-click', chip)"
      >{{ chip.label }}</span
    >
    <ElPopover
      v-if="hidden.length"
      v-model:visible="openPopover"
      trigger="click"
      placement="bottom"
      :width="180"
      popper-class="overflow-chips-popover"
    >
      <template #reference>
        <button
          type="button"
          class="overflow-chip overflow-chip--more"
          :aria-label="`另有 ${hidden.length} 个标签：${hidden.map(c => c.label).join('、')}`"
          @click.stop
        >
          +{{ hidden.length }}
        </button>
      </template>
      <div class="overflow-chips__list">
        <button
          v-for="chip in hidden"
          :key="chip.key"
          type="button"
          class="overflow-chip"
          :style="chipStyle(chip)"
          @click="
            emit('chip-click', chip);
            openPopover = false;
          "
        >
          {{ chip.label }}
        </button>
      </div>
    </ElPopover>
  </span>
</template>

<style scoped>
.overflow-chips {
  display: inline-flex;
  flex: 0 1 auto;
  gap: 4px;
  align-items: center;
  min-width: 0;
  overflow: hidden;
}

/* 标签 chip：文字标签必须「见字」，故 pill 不能退化成正圆。
   `flex: 0 0 auto` + `min-width: 40px` 是 2026-12-23 修回的回归点——
   元信息行固定 232px 宽（columnDefs 的 product 列）里同时挤着类型标签、
   两个悬停显现的入口与 chips，旧的 `flex: 0 1 auto; min-width: 0` 会把
   一两字短标签压到 ≈18px（=高），radius-pill 当场变成圆形、文字被裁掉，
   用户读成「标签没了」。数值与旧 `.tag-chip`（columnRenderers.css）同一口径。 */
.overflow-chip {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  min-width: 40px;
  max-width: 92px;
  height: 18px;
  padding: 0 7px;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  line-height: 1;
  color: var(--text-secondary);
  white-space: nowrap;
  cursor: default;
  background-color: var(--bg-soft);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
  transition:
    color 150ms ease,
    background-color 150ms ease;
}

.overflow-chip.is-clickable {
  cursor: pointer;
}

.overflow-chip.is-clickable:hover,
.overflow-chip:focus-visible {
  color: var(--text-primary);
  background-color: var(--bg-hover);
}

.overflow-chip.is-clickable:focus-visible {
  outline: 1px solid var(--brand-400);
  outline-offset: 1px;
}

.overflow-chip--more {
  flex: none;
  min-width: 0;
  max-width: none;
  padding: 0 4px;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
  cursor: pointer;
  background-color: transparent;
  border-color: transparent;
}

.overflow-chips__list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
</style>
