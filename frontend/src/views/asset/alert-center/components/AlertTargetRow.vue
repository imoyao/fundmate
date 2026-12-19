<!--
  添加预警弹窗里的一行可选标的（源 CNB #1684 三轮）。
  抽成组件是因为两个页签（自选 / 搜索全市场）渲染的是**同一个形态**：
  勾选指示 + 徽标 + 名称 + 编码 + 右侧副信息。复制两份必然走形。
  可点元素用 <button>（可访问性守卫要求可点元素有键盘路径），
  状态用 `aria-pressed` 表达。
-->
<script setup lang="ts">
import { computed } from "vue";
import { identityOf } from "../alertCenterModel";

defineOptions({ name: "AlertTargetRow" });

const props = defineProps<{
  symbol: string;
  name?: string | null;
  asset_type?: string | null;
  venue?: string | null;
  /** 右侧副信息（现价 / 加入自选并设置） */
  quote: string;
  picked: boolean;
}>();

const emit = defineEmits<{
  (e: "toggle"): void;
}>();

const identity = computed(() =>
  identityOf({
    symbol: props.symbol,
    name: props.name,
    asset_type: props.asset_type,
    venue: props.venue
  })
);
</script>

<template>
  <button
    type="button"
    class="atr-row"
    :class="{ 'is-picked': picked }"
    :aria-pressed="picked"
    @click="emit('toggle')"
  >
    <span class="atr-row__check" aria-hidden="true">
      <IconifyIconOffline v-if="picked" icon="ep:check" />
    </span>
    <span class="atr-row__main">
      <span v-if="identity.badge" class="atr-row__badge">{{
        identity.badge
      }}</span>
      <span class="atr-row__name" :class="{ 'is-fallback': identity.fallback }">
        {{ identity.name }}
      </span>
      <span class="atr-row__symbol">{{ identity.code }}</span>
    </span>
    <span class="atr-row__quote">{{ quote }}</span>
  </button>
</template>

<style scoped lang="scss">
.atr-row {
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
}

.atr-row:hover {
  background-color: var(--bg-hover);
}

.atr-row.is-picked {
  background-color: var(--brand-100);
  border-color: var(--brand-400);
}

.atr-row:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}

.atr-row__check {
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
}

.atr-row.is-picked .atr-row__check {
  border-color: var(--brand-500);
}

.atr-row__main {
  display: flex;
  flex: 1;
  gap: var(--space-2);
  align-items: baseline;
  min-width: 0;
}

.atr-row__badge {
  flex-shrink: 0;
  padding: 0 5px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  background: var(--bg-soft);
  border-radius: var(--radius-xs);
}

.atr-row__name {
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-small);
  color: var(--text-primary);
  white-space: nowrap;
}

.atr-row__name.is-fallback {
  color: var(--text-secondary);
}

.atr-row__symbol {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.atr-row__quote {
  flex-shrink: 0;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}
</style>
