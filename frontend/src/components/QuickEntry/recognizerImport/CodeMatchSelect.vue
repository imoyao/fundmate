<!--
  缺码行的代码匹配选择器（AI 识别预览用）。

  为什么是「可搜索下拉」而不是自由输入：代码是持仓/流水的身份键，
  手打一个错字会生成错标的与错误的去重哈希。搜索走统一资产聚合接口，
  选中后代码、名称、类型一起回填，避免只改代码留下名称/类型不一致。
-->
<template>
  <el-select
    :model-value="modelValue"
    class="code-match-select"
    size="small"
    filterable
    remote
    reserve-keyword
    clearable
    placeholder="搜索代码/名称"
    :remote-method="remoteSearch"
    :loading="loading"
    :disabled="disabled"
    @change="onChange"
  >
    <el-option
      v-for="item in options"
      :key="item.code"
      :label="`${item.name}（${item.code}）`"
      :value="item.code"
    />
  </el-select>
</template>

<script setup lang="ts">
import { computed } from "vue";
import {
  useAssetSearch,
  type AssetSearchItem
} from "@/composables/useAssetSearch";

defineOptions({ name: "CodeMatchSelect" });

defineProps<{
  modelValue: string;
  disabled?: boolean;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: string): void;
  (e: "select", item: AssetSearchItem): void;
}>();

/** 只允许可记账品种：经理/指数/组合不是交易行能落的标的 */
const TRADABLE_TYPES = new Set([
  "fund",
  "money_fund",
  "stock",
  "etf",
  "bond",
  "bank_wealth"
]);

const { loading, results, search } = useAssetSearch();
const options = computed(() =>
  results.value.filter(item => TRADABLE_TYPES.has(item.type))
);

function remoteSearch(query: string): void {
  void search(query);
}

function onChange(code: string): void {
  emit("update:modelValue", code);
  const item = options.value.find(option => option.code === code);
  if (item) emit("select", item);
}
</script>

<style scoped>
.code-match-select {
  width: 100%;
}
</style>
