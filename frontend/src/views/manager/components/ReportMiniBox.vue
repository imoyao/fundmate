<!--
  图表卡片外壳（#4167，design.md §8.1）：标题 → 坐标说明 → 分段切窗口 →
  图表插槽 → 来源 `.src` → 读图卡 `.mini`。口径来源由后端给定，不在前端二次计算。
-->
<template>
  <div class="rmb">
    <h3 class="rmb__title">{{ title }}</h3>
    <p v-if="sub" class="rmb__sub">{{ sub }}</p>
    <div v-if="windows?.length" class="rmb__ctrl">
      <span class="rmb__lbl">时间</span>
      <div class="rmb__seg" role="group" :aria-label="`${title} 时间窗口`">
        <button
          v-for="item in windows"
          :key="item.key"
          type="button"
          :class="{ 'is-on': activeWindow === item.key }"
          :aria-pressed="activeWindow === item.key"
          @click="emit('update:activeWindow', item.key)"
        >
          {{ item.label }}
        </button>
      </div>
    </div>
    <div class="rmb__slot"><slot /></div>
    <p v-if="src" class="rmb__src">来源：{{ src }}</p>
    <p v-if="mini" class="rmb__mini"><b>读图：</b>{{ mini }}</p>
  </div>
</template>

<script setup lang="ts">
import type { ReportWindowKey } from "../composables/useManagerReportView";

defineOptions({ name: "ReportMiniBox" });

withDefaults(
  defineProps<{
    title: string;
    sub?: string;
    src?: string;
    mini?: string;
    windows?: Array<{ key: ReportWindowKey; label: string }>;
    activeWindow?: ReportWindowKey;
  }>(),
  { windows: () => [] }
);

const emit = defineEmits<{
  (e: "update:activeWindow", key: ReportWindowKey): void;
}>();
</script>

<style lang="scss" scoped>
.rmb {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: var(--space-4) var(--space-5);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-card);
}

.rmb__title {
  margin: 0 0 var(--space-1);
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.rmb__sub {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.rmb__ctrl {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-2);
}

.rmb__lbl {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.rmb__seg {
  display: inline-flex;
  gap: 2px;
}

.rmb__seg button {
  padding: 2px 8px;
  font-family: var(--font-sans);
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-page);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-xs);
}

.rmb__seg button.is-on {
  color: var(--text-inverse);
  background: var(--brand-600);
  border-color: var(--brand-600);
}

.rmb__src,
.rmb__mini {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.65;
  color: var(--text-tertiary-ink);
}

.rmb__mini {
  padding: var(--space-2) var(--space-3);
  color: var(--text-secondary);
  background: var(--bg-muted);
  border-radius: var(--radius-xs);
}

.rmb__mini b {
  color: var(--text-primary);
}
</style>
