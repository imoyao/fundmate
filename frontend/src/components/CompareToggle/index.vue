<!--
  CompareToggle · 统一的「对比」入口按钮（#1969）。

  与自选 toggle 同级并列，但不写自选：三态
  - 未加入：`＋ 对比`
  - 已加入：`✓ 已加入对比`（点一下移出）
  - 当前品类桶已满：`对比已满 N 个`（点击给引导，不静默丢弃）
  文案、上限、品类互斥全由 `useCompareBasket` 一份判据驱动，避免三处入口三套文案。
-->
<template>
  <el-button
    size="small"
    text
    class="compare-toggle"
    :class="{
      'is-active': active,
      'is-full': isFull && !active
    }"
    :disabled="isFull && !active"
    :title="disabledReason"
    :aria-label="buttonLabel"
    @click="onToggle"
  >
    <IconifyIconOffline
      :icon="active ? 'ep:check' : 'ep:plus'"
      class="compare-toggle__icon"
    />
    {{ buttonLabel }}
  </el-button>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { ElMessage } from "element-plus";
import { Icon as IconifyIconOffline } from "@iconify/vue";
import {
  useCompareBasket,
  COMPARE_LIMITS,
  COMPARE_KIND_LABELS,
  type CompareKind
} from "@/composables/compareBasket";

defineOptions({ name: "CompareToggle" });

const props = defineProps<{
  kind: CompareKind;
  symbol: string;
}>();

const basket = useCompareBasket();
const active = computed(() => basket.has(props.kind, props.symbol));
const limit = computed(() => COMPARE_LIMITS[props.kind]);
const isFull = computed(() => basket.countOf(props.kind) >= limit.value);
const disabledReason = computed(() =>
  isFull.value && !active.value
    ? `最多对比 ${limit.value} 个${COMPARE_KIND_LABELS[props.kind]}，先移除一个`
    : ""
);
const buttonLabel = computed(() =>
  active.value
    ? "已加入对比"
    : isFull.value
      ? `对比已满 ${limit.value} 个`
      : "对比"
);

function onToggle() {
  const res = basket.toggle(props.kind, props.symbol);
  if (res.action === "limit") {
    ElMessage.warning(disabledReason.value);
  }
}
</script>

<style scoped>
/* 交互元素键盘焦点：design.md 双环 --focus-ring */
.compare-slot__remove:focus-visible,
.compare-slot--add:focus-visible,
.compare-dock__remove:focus-visible,
.compare-toggle:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}

.compare-toggle {
  color: var(--text-secondary);
  transition:
    color 150ms ease,
    background-color 150ms ease;
}

.compare-toggle:hover:not(:disabled) {
  color: var(--brand-700);
  background-color: var(--brand-100);
}

.compare-toggle.is-active {
  font-weight: 600;
  color: var(--brand-700);
  background-color: var(--brand-100);
}

.compare-toggle.is-full {
  color: var(--text-disabled);
  cursor: not-allowed;
}
</style>
