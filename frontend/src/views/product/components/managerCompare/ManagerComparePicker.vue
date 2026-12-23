<!--
  经理对比的「添加经理」选择器（#1945）。

  搜索走全局唯一入口 `useAssetSearch`（后端聚合搜索，`asset_type==='manager'` 那一类），
  这里只做过滤与取值——**不从搜索结果里自己猜 mgr_code**：后端给的是 `MGR_<mgr_code>`，
  剥前缀由独立函数 `bareCode` 收口（与后端 `bare_manager_code` 同语义）。
-->
<script setup lang="ts">
import { ref } from "vue";
import { useAssetSearch } from "@/composables/useAssetSearch";
import { MAX_MANAGERS, bareCode } from "./managerCompareModel";

defineOptions({ name: "ManagerComparePicker" });

const props = defineProps<{
  /** 已选经理的裸 mgr_code 列表 */
  codes: string[];
  /** 是否已达人数上限（达上限时禁用选择器并给一行提示） */
  full: boolean;
}>();

const emit = defineEmits<{
  (e: "add", code: string): void;
  (e: "remove", code: string): void;
}>();

const DEFAULT_PLACEHOLDER =
  "输入经理姓名搜索，如「张坤」「葛兰」；最多对比 4 位";

const {
  search: runSearch,
  results: searchResults,
  loading: loading
} = useAssetSearch();

const selected = ref<string>("");
const options = ref<{ code: string; name: string; company: string }[]>([]);

async function remoteSearch(query: string) {
  selected.value = "";
  if (!query || !query.trim()) {
    options.value = [];
    return;
  }
  const items = await runSearch(query);
  options.value = items
    .filter(item => item.type === "manager" && bareCode(item.code))
    .map(item => ({
      code: bareCode(item.code),
      name: item.name,
      company: String(item.extra?.company ?? "")
    }));
}

function onPick(code: string) {
  if (!code) return;
  emit("add", code);
  selected.value = "";
}
</script>

<template>
  <div class="mc-picker">
    <el-select
      v-model="selected"
      remote
      filterable
      reserve-keyword
      :loading="loading"
      :disabled="props.full"
      :placeholder="DEFAULT_PLACEHOLDER"
      class="mc-picker__select"
      aria-label="搜索并添加要对比的基金经理"
      :remote-method="remoteSearch"
      @change="onPick"
    >
      <el-option
        v-for="item in options"
        :key="item.code"
        :label="item.name"
        :value="item.code"
      >
        <span class="mc-picker__name">{{ item.name }}</span>
        <span v-if="item.company" class="mc-picker__company">{{
          item.company
        }}</span>
      </el-option>
    </el-select>

    <ul v-if="props.codes.length" class="mc-picker__chips">
      <li v-for="code in props.codes" :key="code" class="mc-picker__chip">
        <span class="mc-picker__chip-code">{{ code }}</span>
        <button
          type="button"
          class="mc-picker__chip-remove"
          :aria-label="`移除经理 ${code}`"
          @click="emit('remove', code)"
        >
          移除
        </button>
      </li>
    </ul>

    <p v-if="props.full" class="mc-picker__hint">
      已达上限，最多同时对比 {{ MAX_MANAGERS }} 位经理
    </p>
  </div>
</template>

<style lang="scss" scoped>
.mc-picker {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.mc-picker__select {
  width: 100%;
}

.mc-picker__name {
  margin-right: var(--space-2);
}

.mc-picker__company,
.mc-picker__chip-code,
.mc-picker__hint {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.mc-picker__chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}

.mc-picker__chip {
  display: inline-flex;
  gap: var(--space-2);
  align-items: center;
  padding: 0 var(--space-2);
  background: var(--bg-soft);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-pill);
}

.mc-picker__chip-remove {
  padding: 0 2px;
  font-size: var(--text-label);
  color: var(--brand-ink);
  cursor: pointer;
  background: transparent;
  border: 0;

  &:focus-visible {
    outline: 2px solid var(--brand-700);
    outline-offset: 2px;
  }
}

.mc-picker__hint {
  margin: 0;
}
</style>
