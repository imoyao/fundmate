<template>
  <!-- 顶部导航与标题：右侧补当前上下文（哪个账户、在记什么），
       滚到表单中段时也知道自己在做什么。 -->
  <div class="flex flex-wrap items-center gap-3 mb-4">
    <el-button text @click="emit('back')">
      <IconifyIconOffline icon="ep:arrow-left" class="mr-1 text-lg" /> 返回
    </el-button>
    <h2 class="text-xl font-bold" :style="{ color: 'var(--text-primary)' }">
      {{ title }}
    </h2>
    <span
      v-if="context"
      class="ml-auto text-xs"
      :style="{ color: 'var(--text-tertiary-ink)' }"
    >
      {{ context }}
    </span>
  </div>
</template>

<script setup lang="ts">
import { IconifyIconOffline } from "@/components/ReIcon";

withDefaults(
  defineProps<{
    title?: string;
    /** 右上角上下文，如「招商证券 · 买入」；空串即不显示 */
    context?: string;
  }>(),
  { title: "完整记账", context: "" }
);

const emit = defineEmits<{ (e: "back"): void }>();
</script>
