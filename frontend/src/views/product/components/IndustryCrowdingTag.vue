<!--
  持仓表「拥挤度」单元格：行业拥挤度分位（0-100），按申万代码与行业对齐。
  缺数（无行业映射 / 拥挤度无分位）显「—」，不按 0 展示。
  hover 的 title 带出当前分位口径（综合拥挤度 / 成交额占比分位），两种口径不混讲。
-->
<script setup lang="ts">
import type { CrowdingCell } from "./marketContextModel";

defineOptions({ name: "IndustryCrowdingTag" });

const props = defineProps<{
  cell: CrowdingCell | null | undefined;
}>();
</script>

<template>
  <span
    v-if="props.cell && props.cell.pct != null"
    class="crowding-tag"
    :class="props.cell.colorClass"
    :title="
      props.cell.basis + '分位' + (props.cell.stale ? '（数据暂未更新）' : '')
    "
  >
    {{ props.cell.pct.toFixed(1) }}%
    <span v-if="props.cell.stale" class="crowding-tag__stale">滞后</span>
  </span>
  <span v-else class="crowding-tag crowding-tag--empty">—</span>
</template>

<style scoped>
.crowding-tag {
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.crowding-tag.val-low {
  color: var(--temp-low-ink, var(--temp-low));
}

.crowding-tag.val-high {
  color: var(--temp-high-ink, var(--temp-high));
}

.crowding-tag--empty {
  color: var(--text-secondary);
}

.crowding-tag__stale {
  margin-left: var(--space-1);
  font-size: var(--text-label);
  color: var(--text-secondary);
}
</style>
