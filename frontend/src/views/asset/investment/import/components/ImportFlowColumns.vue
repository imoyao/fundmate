<!--
  导入流程共用两列骨架：左列决策、右列详情。

  与 ImportSteps.vue / ImportFlowCard.vue 同一层，供文件导入与 MCP 流水导入共用。
  左列宽度由调用方给（令牌变量避开内联样式盖掉窄屏断点），窄屏自动堆叠。
-->
<template>
  <div class="import-flow-cols" :style="{ '--import-side-width': sideWidth }">
    <slot />
  </div>
</template>

<script setup lang="ts">
withDefaults(defineProps<{ sideWidth?: string }>(), { sideWidth: "340px" });
</script>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.import-flow-cols {
  display: grid;
  grid-template-columns: var(--import-side-width) minmax(0, 1fr);
  gap: var(--space-3);
  align-items: start;

  @include bp.below("lg") {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
