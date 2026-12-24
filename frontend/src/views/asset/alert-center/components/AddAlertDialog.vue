<!--
  添加预警（源 CNB #1684 三轮：ui-ux 系统性意见第 3 条——「参考页面你一点没读」）。

  owner 的参考页（同花顺「预警对象选择」）核心是**多选 + 全选 + 批量**：
  「○ 多选列表 → 底部全选 → 批量去添加」。二轮版做成单选 +「去设置」，
  与参考页语义不符，也浪费了配额管理的批量能力。本版：

  - 「自选」页签：列出**还没设过提醒**的标的，多选（`aria-pressed`）+「全选本页」；
  - 「搜索全市场」页签：按名称/代码搜全市场（`useAssetSearch`，全站唯一搜索入口），
    同样多选；**提醒与自选已解耦**（#3854 / 源 CNB #1877）——池外标的（还没加自选、
    也没有持仓）也能直接设提醒，页面不再要求「先加入自选」（后端读路径
    `collect_targets` 已并上「仅规则」业务键，配了就会响）；
  - 无行情品类（经理 / 投顾组合 / 指数）**不支持**：后端会 422，前端直接滤掉并说明；
  - 产品详情页页头的 `ProductAlertButton`（#3934）是单只标的的快捷入口，与这里共用
    `saveAlertDrafts` 写入实现；
  - 底部主按钮带计数「去设置（N）」；勾选数按剩余额度封顶，接近上限给渐进提示
    （见 `useAlertTargetPicker` 与 `quotaView`）。

  阈值仍在「设阈值」这一步做（`AlertRuleEditor` 已有且口径复杂：四类规则 + 距离提示 +
  现价精度），复制一份必然漂移。两步分工保持不变。
-->
<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import SearchInput from "@/components/SearchInput/index.vue";
import { useAssetSearch } from "@/composables/useAssetSearch";
import { formatPrice } from "@/utils/pricePrecision";
import type {
  WatchlistAlertOverviewRow,
  WatchlistAlertQuota
} from "@/api/watchlistAlerts";
import { quotaView, supportsAlert } from "../alertCenterModel";
import {
  rowTargetOf,
  searchTargetOf,
  useAlertTargetPicker,
  type AddAlertTarget
} from "../composables/useAlertTargetPicker";
import AlertTargetRow from "./AlertTargetRow.vue";

defineOptions({ name: "AddAlertDialog" });

export type { AddAlertTarget };

const props = defineProps<{
  modelValue: boolean;
  /** 还没设过提醒的自选（「自选」页签的候选） */
  candidates: WatchlistAlertOverviewRow[];
  quota: WatchlistAlertQuota | null;
  saving?: boolean;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "confirm", targets: AddAlertTarget[]): void;
}>();

const visible = computed({
  get: () => props.modelValue,
  set: (v: boolean) => emit("update:modelValue", v)
});

const tab = ref<"watchlist" | "market">("watchlist");
const keyword = ref("");

const tabOptions = [
  { label: "自选", value: "watchlist" as const },
  { label: "搜索全市场", value: "market" as const }
];

const {
  results: searchResults,
  search,
  clear,
  loading: searching
} = useAssetSearch();

const {
  picked,
  isPicked,
  allPickedOf,
  partiallyPickedOf,
  toggle,
  toggleSelectAll,
  clear: clearPicked
} = useAlertTargetPicker(() => props.quota);

watch(keyword, kw => {
  if (tab.value !== "market") return;
  if (!kw.trim()) {
    clear();
    return;
  }
  void search(kw);
});

/** 切页签时清掉上一页的关键字（已选保留——两页签是同一个选择集合） */
watch(tab, next => {
  if (next === "watchlist") {
    keyword.value = "";
    clear();
  }
});

watch(
  () => props.modelValue,
  open => {
    if (!open) return;
    clearPicked();
    tab.value = "watchlist";
    keyword.value = "";
    clear();
  }
);

const quotaHint = computed(() => quotaView(props.quota).hint);

/** 当前页签的候选（顺序即展示顺序） */
const pagePool = computed(() =>
  tab.value === "watchlist"
    ? props.candidates.map(row => ({
        symbol: row.item.symbol,
        name: row.item.name,
        asset_type: row.item.asset_type ?? null,
        venue: row.item.venue ?? null,
        quote: rowQuote(row)
      }))
    : searchResults.value
        .filter(hit => supportsAlert(hit.type))
        .map(hit => ({
          symbol: hit.symbol,
          name: hit.name,
          asset_type: hit.type ?? null,
          venue: hit.venue ?? null,
          quote: "可直接设提醒"
        }))
);

const pageSymbols = computed(() => pagePool.value.map(row => row.symbol));
const allPickedOnPage = computed(() => allPickedOf(pageSymbols.value));
/** 本页只勾了一部分（额度封顶时全选就落这个态）⇒ 全选框画半选，不画成「未选中」 */
const somePickedOnPage = computed(() => partiallyPickedOf(pageSymbols.value));

/** 本页已勾几只（只用于把数量念出来——半选态本身由 indeterminate 表达） */
const pickedCountOnPage = computed(
  () => pageSymbols.value.filter(s => isPicked(s)).length
);
/**
 * 全选框的可访问名带上数量。
 * 半选态已经由 `indeterminate` 向读屏暴露成 `checked="mixed"`（实测 element-plus 2.14.9
 * 给 label 加了 `aria-checked="mixed"`），所以这里**不重复**说「部分选中」，
 * 只补 indeterminate 说不了的那一项：已选几只。
 */
const selectAllAriaLabel = computed(
  () =>
    `全选本页：已选 ${pickedCountOnPage.value} / ${pageSymbols.value.length}`
);

/** 全选框的组件实例（只用来在半选态点击后把原生 input 的状态对齐回来） */
const selectAllRef = ref<{ $el?: HTMLElement } | null>(null);

function rowQuote(row: WatchlistAlertOverviewRow): string {
  const q = row.quote;
  if (!row.has_quote) return "无行情";
  if (q.latest == null) return "暂无行情";
  return `现价 ${formatPrice(q.latest, (row.item.asset_type ?? "").toLowerCase())}`;
}

function rowTarget(row: WatchlistAlertOverviewRow) {
  return rowTargetOf(row);
}

function marketTarget(symbol: string) {
  const hit = searchResults.value.find(item => item.symbol === symbol);
  return hit ? searchTargetOf(hit) : null;
}

/** 按当前页签把 symbol 解析成选中项再切换（两侧都带业务键 key；自选行另带 itemId） */
function onToggle(symbol: string): void {
  if (tab.value === "watchlist") {
    const row = props.candidates.find(c => c.item.symbol === symbol);
    if (row) {
      toggle(rowTarget(row));
      return;
    }
  }
  const target = marketTarget(symbol);
  if (target) toggle(target);
}

/**
 * 点完「全选本页」后，把原生 input 的 checked / indeterminate 再对齐一次。
 *
 * 半选态下 `model-value` 前后都是 false（`allPickedOnPage` 没变），
 * Vue 的 `vModelCheckbox` 见 `value === oldValue` 直接 return、不写回 DOM；
 * 而浏览器激活 checkbox 时会**清掉 indeterminate 并把 checked 翻转**
 * ⇒ 视觉仍是半选（class 来自 props）、DOM 却在 true/false 之间交替，
 * 读屏念的 `checked` 也跟着在 mixed / true / false 之间漂（实测 CDP AX 树）。
 * 故这里按 props 复算一次，三处口径（视觉 / DOM / 无障碍树）统一。
 */
function syncSelectAllDom(): void {
  const input =
    selectAllRef.value?.$el?.querySelector<HTMLInputElement>("input");
  if (!input) return;
  input.indeterminate = somePickedOnPage.value;
  input.checked = allPickedOnPage.value;
}

function onToggleSelectAll(): void {
  const pool =
    tab.value === "watchlist"
      ? props.candidates.map(rowTarget)
      : searchResults.value
          .map(hit => marketTarget(hit.symbol))
          .filter((t): t is NonNullable<typeof t> => t !== null);
  toggleSelectAll(pool, pageSymbols.value);
  void nextTick(syncSelectAllDom);
}

function confirm(): void {
  if (!picked.value.length) return;
  emit("confirm", picked.value);
  visible.value = false;
}
</script>

<template>
  <el-dialog
    v-model="visible"
    title="添加预警 · 选择对象"
    :width="'var(--dialog-width-compact)'"
    append-to-body
  >
    <p class="aad-hint">
      可多选，勾好后统一点「去设置」逐只设阈值。
      <span v-if="quotaHint" class="aad-quota">{{ quotaHint }}</span>
    </p>

    <div class="aad-tabs">
      <SegmentedControl
        v-model="tab"
        :options="tabOptions"
        block
        aria-label="预警对象来源"
      />
    </div>

    <SearchInput
      v-if="tab === 'market'"
      v-model="keyword"
      size="block"
      aria-label="搜索全市场标的"
      placeholder="输入名称或代码，如「贵州茅台」「600519」"
    />

    <p v-if="tab === 'watchlist' && !candidates.length" class="aad-empty">
      自选与持仓里的标的都已经设过提醒了。切到「搜索全市场」可以添加新的标的。
    </p>
    <p v-else-if="tab === 'market' && searching" class="aad-empty">搜索中…</p>
    <p
      v-else-if="tab === 'market' && keyword.trim() && !searchResults.length"
      class="aad-empty"
    >
      没有找到匹配的标的。
    </p>
    <el-scrollbar v-else max-height="300px">
      <ul class="aad-list">
        <li v-for="row in pagePool" :key="row.symbol">
          <AlertTargetRow
            :symbol="row.symbol"
            :name="row.name"
            :asset-type="row.asset_type"
            :venue="row.venue"
            :quote="row.quote"
            :picked="isPicked(row.symbol)"
            @toggle="onToggle(row.symbol)"
          />
        </li>
      </ul>
    </el-scrollbar>

    <p v-if="tab === 'market'" class="aad-tip">
      全市场标的可直接搜索并设提醒，不必先加入自选。经理 / 投顾组合 /
      指数没有可比行情， 不支持设提醒（已从结果里滤掉）。
    </p>

    <template #footer>
      <div class="aad-foot">
        <el-checkbox
          ref="selectAllRef"
          class="aad-foot__all"
          :model-value="allPickedOnPage"
          :indeterminate="somePickedOnPage"
          :aria-label="selectAllAriaLabel"
          :disabled="!pageSymbols.length"
          @change="onToggleSelectAll"
        >
          全选本页
        </el-checkbox>
        <div class="aad-foot__actions">
          <el-button size="large" @click="visible = false">取消</el-button>
          <el-button
            type="primary"
            size="large"
            :disabled="!picked.length"
            :loading="saving"
            @click="confirm"
          >
            去设置（{{ picked.length }}）
          </el-button>
        </div>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped lang="scss">
.aad-hint {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
  margin: 0 0 var(--space-3);
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.aad-quota {
  color: var(--text-tertiary-ink);
}

.aad-tabs {
  margin-bottom: var(--space-3);
}

.aad-list {
  padding: 0;
  margin: 0;
  list-style: none;
}

.aad-empty {
  margin: var(--space-3) 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.aad-tip {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.aad-foot {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
}

.aad-foot__all {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.aad-foot__actions {
  display: inline-flex;
  gap: var(--space-2);
  align-items: center;
}
</style>
