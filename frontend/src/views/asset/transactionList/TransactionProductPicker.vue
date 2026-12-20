<template>
  <!-- 单产品筛选：按代码或名称远程搜索（走全局资产搜索入口），选中后只显示该产品的流水 -->
  <el-select
    :model-value="modelValue || undefined"
    class="txn-product-picker"
    filterable
    remote
    reserve-keyword
    clearable
    :remote-method="onSearch"
    :loading="loading"
    placeholder="搜索产品名称或代码"
    aria-label="按产品名称或代码筛选"
    @update:model-value="onPick"
  >
    <el-option
      v-for="opt in options"
      :key="opt.code"
      :label="opt.label"
      :value="opt.code"
    >
      <span class="txn-product-picker__code">{{ opt.code }}</span>
      <span class="txn-product-picker__name">{{
        opt.name || "按此代码筛选"
      }}</span>
    </el-option>
    <template #empty>
      <p class="txn-product-picker__empty">
        {{ loading ? "搜索中…" : "没有匹配的产品" }}
      </p>
    </template>
  </el-select>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useAssetSearch } from "@/composables/useAssetSearch";

defineOptions({ name: "TransactionProductPicker" });

interface ProductOption {
  code: string;
  name: string;
  label: string;
}

const props = defineProps<{
  modelValue: string;
}>();
const emit = defineEmits<{
  "update:modelValue": [value: string];
}>();

const { search, loading, clear } = useAssetSearch();
const searched = ref<ProductOption[]>([]);
let reqSeq = 0;

/** 手输的代码形态（场内 / 场外基金 / 港股 / 美股 ticker）：搜不到时仍可按码筛 */
function looksLikeCode(q: string): boolean {
  return (
    /^(?:SH|SZ|BJ)?\d{6}$/i.test(q) ||
    /^\d{5}\.HK$/i.test(q) ||
    /^[A-Z]{1,5}(?:\.[A-Z])?$/i.test(q)
  );
}

function toOption(item: { code: string; name: string }): ProductOption {
  return {
    code: item.code,
    name: item.name,
    label: item.name ? `${item.code} ${item.name}` : item.code
  };
}

/**
 * 候选项：搜索列表 + 当前已选值兜底。
 * `?symbol=` 预筛带进来的代码可能还不在搜索结果里，不补进候选的话
 * el-select 找不到匹配 option 会把选中框显示成空白。
 */
const options = computed<ProductOption[]>(() => {
  const current = props.modelValue;
  if (!current) return searched.value;
  if (searched.value.some(opt => opt.code === current)) return searched.value;
  return [toOption({ code: current, name: "" }), ...searched.value];
});

async function onSearch(query: string) {
  const q = query.trim();
  const my = ++reqSeq;
  if (!q) {
    searched.value = [];
    clear();
    return;
  }
  const items = await search(q);
  if (my !== reqSeq) return;
  const next = items.map(toOption);
  // 聚合搜索未收录但用户明确输入了代码（历史 / 小众标的）：留一个按代码筛选入口
  if (
    looksLikeCode(q) &&
    !next.some(opt => opt.code.toUpperCase() === q.toUpperCase())
  ) {
    next.push(toOption({ code: q.toUpperCase(), name: "" }));
  }
  searched.value = next;
}

function onPick(value: unknown) {
  emit("update:modelValue", typeof value === "string" ? value : "");
}

/** 外部带入的 symbol 补查一次名称，选中框不只剩裸码 */
async function resolvePreset(code: string) {
  if (!code || searched.value.some(opt => opt.code === code)) return;
  const my = ++reqSeq;
  const items = await search(code);
  if (my !== reqSeq) return;
  const hit = items.find(opt => opt.code === code);
  if (hit) searched.value = [toOption(hit), ...searched.value];
}

watch(
  () => props.modelValue,
  code => {
    if (code) void resolvePreset(code);
  },
  { immediate: true }
);
</script>

<style scoped>
.txn-product-picker {
  min-width: 0;
}

.txn-product-picker__code {
  margin-right: var(--space-2);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.txn-product-picker__name {
  color: var(--text-primary);
}

.txn-product-picker__empty {
  padding: var(--space-3) 0;
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
  text-align: center;
}
</style>
