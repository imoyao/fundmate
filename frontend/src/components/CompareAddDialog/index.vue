<!--
  CompareAddDialog · 对比篮子「页内搜索添加」弹层（docs/design/fund-compare-design.md §10.1）。

  两个宿主（CompareToggle / 对比页「+ 添加标的」）只负责开关，本组件自行完成：
  搜索（走全局唯一入口 useAssetSearch）→ 按当前 kind 过滤 → 加入/移除（toggle）→
  写展示名（rememberName）→ 「开始对比（N）」跳 /compare/:assetType?symbols=...。
  搜索是通用资产搜索，非当前品类的结果不硬塞进这个桶（退化说明见 compareAddModel）。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { Icon as IconifyIconOffline } from "@iconify/vue";
import { useAssetSearch } from "@/composables/useAssetSearch";
import {
  useCompareBasket,
  COMPARE_DOT_TOKENS,
  COMPARE_LIMITS,
  type CompareKind
} from "@/composables/compareBasket";
import {
  KIND_SEARCH_HINT,
  addLimitHint,
  canStartCompare,
  candidateMetaText,
  dialogTitle,
  filterCompareCandidates,
  searchPlaceholder,
  startCompareLabel,
  type CompareSearchCandidate
} from "./compareAddModel";

defineOptions({ name: "CompareAddDialog" });

const props = defineProps<{
  modelValue: boolean;
  kind: CompareKind;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
}>();

const router = useRouter();
const basket = useCompareBasket();
const { results, loading, search, clear } = useAssetSearch();

const query = ref("");
const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit("update:modelValue", value)
});

const symbols = computed(() => basket.symbolsOf(props.kind));
const limit = computed(() => COMPARE_LIMITS[props.kind]);
const candidates = computed(() =>
  filterCompareCandidates(props.kind, results.value)
);

// 开关弹层都清空搜索：避免下次打开残留上一次的查询与结果
watch(
  () => props.modelValue,
  () => {
    query.value = "";
    clear();
  }
);

// 输入即防抖搜索（search 自带 300ms 防抖与旧响应丢弃）
watch(query, text => {
  void search(text);
});

function dotToken(index: number) {
  return COMPARE_DOT_TOKENS[index % COMPARE_DOT_TOKENS.length];
}

function onPick(candidate: CompareSearchCandidate) {
  if (basket.has(props.kind, candidate.symbol)) {
    basket.remove(props.kind, candidate.symbol);
    return;
  }
  const res = basket.toggle(props.kind, candidate.symbol);
  if (res.action === "limit") {
    ElMessage.warning(addLimitHint(props.kind));
    return;
  }
  if (res.action === "added") {
    basket.rememberName(props.kind, candidate.symbol, candidate.name);
  }
}

function close() {
  visible.value = false;
}

function startCompare() {
  if (!canStartCompare(symbols.value.length)) return;
  const joined = [...symbols.value].join(",");
  visible.value = false;
  void router.push({
    name: "ProductCompare",
    params: { assetType: props.kind },
    query: { symbols: joined }
  });
}
</script>

<template>
  <el-dialog
    v-model="visible"
    append-to-body
    :title="dialogTitle(kind)"
    :width="'var(--dialog-width-compact)'"
    class="compare-add-dialog"
  >
    <div class="compare-add">
      <div
        v-if="symbols.length"
        class="compare-add__chips"
        role="list"
        aria-label="已选对比标的"
      >
        <span
          v-for="(symbol, index) in symbols"
          :key="symbol"
          class="compare-add__chip"
          role="listitem"
        >
          <i
            class="compare-add__dot"
            :style="{ backgroundColor: `var(${dotToken(index)})` }"
            aria-hidden="true"
          />
          <span class="compare-add__chip-name">
            {{ basket.nameOf(kind, symbol) }}
          </span>
          <button
            type="button"
            class="compare-add__chip-remove"
            :aria-label="`移除 ${basket.nameOf(kind, symbol)}`"
            @click="basket.remove(kind, symbol)"
          >
            <IconifyIconOffline icon="ep:close" />
          </button>
        </span>
      </div>

      <el-input
        v-model="query"
        clearable
        :placeholder="searchPlaceholder(kind)"
        :aria-label="searchPlaceholder(kind)"
        class="compare-add__input"
      >
        <template #prefix>
          <IconifyIconOffline icon="ep:search" />
        </template>
      </el-input>

      <p v-if="loading" class="compare-add__hint" role="status">搜索中…</p>
      <ul
        v-else-if="candidates.length"
        class="compare-add__results"
        role="list"
      >
        <li v-for="item in candidates" :key="item.symbol">
          <button
            type="button"
            class="compare-add__row"
            :class="{ 'is-picked': basket.has(kind, item.symbol) }"
            :aria-pressed="basket.has(kind, item.symbol)"
            :aria-label="`${basket.has(kind, item.symbol) ? '移出' : '加入'} ${item.name}`"
            @click="onPick(item)"
          >
            <span class="compare-add__row-main">
              <span class="compare-add__row-name">{{ item.name }}</span>
              <!-- 次要行文案走 candidateMetaText：经理只显所属公司（不露裸哈希），
                   无公司则整行不渲染；其余品类维持「编码 · 公司」原样。 -->
              <span
                v-if="candidateMetaText(item, kind)"
                class="compare-add__row-meta"
              >
                {{ candidateMetaText(item, kind) }}
              </span>
            </span>
            <span class="compare-add__row-state">
              {{ basket.has(kind, item.symbol) ? "已加入" : "加入" }}
            </span>
          </button>
        </li>
      </ul>
      <p v-else-if="query.trim()" class="compare-add__hint">
        {{ KIND_SEARCH_HINT }}
      </p>
    </div>

    <template #footer>
      <div class="compare-add__footer">
        <span class="compare-add__count"
          >已选 {{ symbols.length }} / {{ limit }}</span
        >
        <div class="compare-add__acts">
          <el-button size="small" @click="close">关闭</el-button>
          <el-button
            type="primary"
            size="small"
            :disabled="!canStartCompare(symbols.length)"
            @click="startCompare"
          >
            {{ startCompareLabel(symbols.length) }}
          </el-button>
        </div>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.compare-add {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.compare-add__chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}

.compare-add__chip {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  max-width: 100%;
  padding: 2px var(--space-2);
  font-size: var(--text-label);
  color: var(--text-secondary);
  background-color: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

.compare-add__dot {
  flex: none;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.compare-add__chip-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.compare-add__chip-remove {
  display: inline-flex;
  flex: none;
  align-items: center;
  padding: 0;
  color: var(--text-tertiary-ink);
  cursor: pointer;
  background: none;
  border: none;
  transition: color 150ms ease;
}

.compare-add__chip-remove:hover {
  color: var(--brand-700);
}

.compare-add__input {
  width: 100%;
}

.compare-add__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.compare-add__results {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  max-height: 280px;
  padding: 0;
  margin: 0;
  overflow-y: auto;
  list-style: none;
}

.compare-add__row {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: var(--space-2);
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
  transition:
    border-color 150ms ease,
    background-color 150ms ease;
}

.compare-add__row:hover {
  background-color: var(--bg-soft);
  border-color: var(--border-default);
}

.compare-add__row.is-picked {
  border-color: var(--brand-700);
}

.compare-add__row-main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.compare-add__row-name {
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-body);
  white-space: nowrap;
}

.compare-add__row-meta {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.compare-add__row-state {
  flex: none;
  font-size: var(--text-label);
  color: var(--brand-700);
}

.compare-add__footer {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
}

.compare-add__count {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.compare-add__acts {
  display: flex;
  gap: var(--space-1);
  align-items: center;
}

/* 交互元素键盘焦点：design.md 双环 --focus-ring */
.compare-add__chip-remove:focus-visible,
.compare-add__row:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
</style>
