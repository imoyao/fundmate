<!-- 基金引用：名称（编码）+ 新标签页打开详情页（设计稿 §9.6 / §9.8）。
     报告正文提到的每只基金都要同时给出名称与编码；名称可点开新标签页，不中断阅读。 -->
<template>
  <span class="fund-ref">
    <RouterLink
      v-if="code"
      class="fund-ref__link"
      :to="productRoute({ assetType: 'fund', symbol: code })"
      target="_blank"
      rel="noopener noreferrer"
      >{{ label }}</RouterLink
    >
    <span v-else class="fund-ref__plain">{{ name || "—" }}</span>
    <span v-if="code && name" class="fund-ref__code">（{{ code }}）</span>
  </span>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { RouterLink } from "vue-router";
import { productRoute } from "@/utils/productIdentity";

defineOptions({ name: "FundRef" });

const props = defineProps<{
  code?: string | null;
  name?: string | null;
}>();

const label = computed(() => props.name || props.code || "—");
</script>

<style scoped lang="scss">
.fund-ref__link {
  color: var(--brand-ink);
  text-decoration: underline;
  text-underline-offset: 2px;

  &:hover,
  &:focus-visible {
    color: var(--brand-700);
  }
}

.fund-ref__code {
  font-size: 0.92em;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}
</style>
