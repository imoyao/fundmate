<!-- 只读高亮文本（#4167，design.md §6）：分段渲染，不用 v-html。 -->
<template>
  <span class="rht">
    <template v-for="(seg, index) in segments" :key="index">
      <mark v-if="seg.highlight" class="rht__hl">{{ seg.text }}</mark>
      <template v-else>{{ seg.text }}</template>
    </template>
  </span>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { splitHighlight } from "../composables/useManagerReportHighlight";

defineOptions({ name: "ReportHighlightText" });

const props = defineProps<{ text: string }>();
const segments = computed(() => splitHighlight(props.text));
</script>

<style lang="scss" scoped>
.rht {
  margin: 0;
  font-size: var(--text-small);
  line-height: 1.75;
  color: var(--text-secondary);
}

.rht__hl {
  padding: 0 2px;
  font-weight: 600;
  color: inherit;
  background: linear-gradient(transparent 58%, var(--brand-100) 58%);
}
</style>
