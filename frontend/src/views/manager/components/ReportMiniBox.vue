<!--
  图表卡片外壳（#4167，design.md §8.1）：标题行（左侧标题与坐标说明、右侧统一分段控件）→
  图表插槽 → 来源 `.src` → 读图卡 `.mini`。口径来源由后端给定，不在前端二次计算。
  时间窗口复用全站唯一 `SegmentedControl`，不再自绘第二套按钮组。
-->
<template>
  <div class="rmb">
    <div class="rmb__hd">
      <div class="rmb__titles">
        <h3 class="rmb__title">{{ title }}</h3>
        <p v-if="sub" class="rmb__sub">{{ sub }}</p>
      </div>
      <SegmentedControl
        v-if="windows?.length && activeWindow"
        :model-value="activeWindow"
        :options="windowOptions"
        size="small"
        :aria-label="`${title} 时间窗口`"
        @update:model-value="emit('update:activeWindow', $event)"
      />
    </div>
    <div class="rmb__slot"><slot /></div>
    <p v-if="src" class="rmb__src">来源：{{ src }}</p>
    <p v-if="mini" class="rmb__mini"><b>读图：</b>{{ mini }}</p>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import type { ReportWindowKey } from "../composables/useManagerReportView";

defineOptions({ name: "ReportMiniBox" });

const props = withDefaults(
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

const windowOptions = computed(() =>
  (props.windows || []).map(item => ({ label: item.label, value: item.key }))
);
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

.rmb__hd {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: var(--space-2);
}

.rmb__titles {
  min-width: 0;
}

.rmb__title {
  margin: 0 0 var(--space-1);
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.rmb__sub {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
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
