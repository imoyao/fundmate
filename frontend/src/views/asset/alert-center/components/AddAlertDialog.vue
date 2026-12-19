<!--
  添加预警（源 CNB #1684 二轮：用户「增加一个添加预警的按钮，或者搜索框。可以搜索设置
  自选预警和全市场预警」+ 参考同花顺「预警对象选择」页：自选 / 搜索 两个页签）。

  交互：
  - 「自选」页签：列出**还没设过提醒**的自选标的，点一行即选中（再点一次取消）；
  - 「搜索」页签：按名称/代码搜全市场（走 `useAssetSearch`，全站唯一搜索入口），
    选中一个不在自选里的标的时，先在提交时把它加进自选（规则挂在自选行上）。
  - 底部主按钮「去设置」：选了标的就**就地展开**那条标的的规则编辑器（父层负责）。

  为什么不是直接在这里编辑阈值：阈值编辑器（AlertRuleEditor）已有且口径复杂
  （四类规则 + 距离提示 + 现价精度），复制一份必然漂移。这里是「选对象」这一步，
  与同花顺那张参考页的分工一致。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import SearchInput from "@/components/SearchInput/index.vue";
import { useAssetSearch } from "@/composables/useAssetSearch";
import { formatPrice } from "@/utils/pricePrecision";
import type {
  WatchlistAlertOverviewRow,
  WatchlistAlertQuota
} from "@/api/watchlistAlerts";
import { canAddAlert, quotaText } from "../alertCenterModel";

defineOptions({ name: "AddAlertDialog" });

/** 选中的标的：要么是已有自选行（带 id），要么是搜索结果里的全市场标的（提交时入自选） */
export interface AddAlertTarget {
  itemId: number | null;
  symbol: string;
  name: string;
  asset_type?: string | null;
  venue?: string | null;
  market?: string | null;
}

const props = defineProps<{
  modelValue: boolean;
  /** 还没设过提醒的自选（「自选」页签的候选） */
  candidates: WatchlistAlertOverviewRow[];
  quota: WatchlistAlertQuota | null;
  saving?: boolean;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "confirm", target: AddAlertTarget): void;
}>();

const visible = computed({
  get: () => props.modelValue,
  set: (v: boolean) => emit("update:modelValue", v)
});

const tab = ref<"watchlist" | "market">("watchlist");
const keyword = ref("");
const selected = ref<AddAlertTarget | null>(null);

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

watch(keyword, kw => {
  if (tab.value !== "market") return;
  if (!kw.trim()) {
    clear();
    return;
  }
  void search(kw);
});

/** 切页签时清掉上一页的选择与关键字（否则「搜出来的那只见不到、却还选着」） */
watch(tab, next => {
  selected.value = null;
  if (next === "watchlist") {
    keyword.value = "";
    clear();
  }
});

watch(
  () => props.modelValue,
  open => {
    if (!open) return;
    selected.value = null;
    tab.value = "watchlist";
    keyword.value = "";
    clear();
  }
);

function pickRow(row: WatchlistAlertOverviewRow): void {
  selected.value = {
    itemId: row.item.id,
    symbol: row.item.symbol,
    name: row.item.name,
    asset_type: row.item.asset_type ?? null,
    venue: row.item.venue ?? null
  };
}

function pickMarket(code: string): void {
  const hit = searchResults.value.find(item => item.symbol === code);
  if (!hit) return;
  selected.value = {
    itemId: null,
    symbol: hit.symbol,
    name: hit.name,
    asset_type: hit.type ?? null,
    venue: hit.venue ?? null,
    market: hit.market ?? null
  };
}

function isPickedRow(row: WatchlistAlertOverviewRow): boolean {
  return selected.value?.symbol === row.item.symbol;
}

function isPickedMarket(code: string): boolean {
  return selected.value?.symbol === code;
}

const quotaFull = computed(() => !canAddAlert(props.quota));

function rowQuote(row: WatchlistAlertOverviewRow): string {
  const q = row.quote;
  if (!row.has_quote) return "无行情";
  if (q.latest == null) return "暂无行情";
  return `现价 ${formatPrice(q.latest, (row.item.asset_type ?? "").toLowerCase())}`;
}

function confirm(): void {
  if (quotaFull.value) {
    ElMessage.warning("免费版提醒条数已达上限（开通后不限）");
    return;
  }
  if (!selected.value) {
    ElMessage.warning("请先选择一只标的");
    return;
  }
  emit("confirm", selected.value);
  visible.value = false;
}
</script>

<template>
  <el-dialog
    v-model="visible"
    title="添加预警"
    :width="'var(--dialog-width-compact)'"
    append-to-body
  >
    <p class="aad-hint">
      先选一只标的，再给它设提醒线。
      <span v-if="quota" class="aad-quota">{{ quotaText(quota) }}</span>
    </p>

    <div class="aad-tabs">
      <SegmentedControl
        v-model="tab"
        :options="tabOptions"
        block
        aria-label="预警对象来源"
      />
    </div>

    <template v-if="tab === 'watchlist'">
      <p v-if="!candidates.length" class="aad-empty">
        你的自选里还没有「未设提醒」的标的了。切到「搜索全市场」可以添加新的标的。
      </p>
      <el-scrollbar v-else max-height="300px">
        <ul class="aad-list">
          <li v-for="row in candidates" :key="row.item.id">
            <button
              type="button"
              class="aad-row"
              :class="{ 'is-picked': isPickedRow(row) }"
              :aria-pressed="isPickedRow(row)"
              @click="pickRow(row)"
            >
              <span class="aad-row__main">
                <span class="aad-row__name">{{ row.item.name }}</span>
                <span class="aad-row__symbol">{{ row.item.symbol }}</span>
              </span>
              <span class="aad-row__quote">{{ rowQuote(row) }}</span>
            </button>
          </li>
        </ul>
      </el-scrollbar>
    </template>

    <template v-else>
      <SearchInput
        v-model="keyword"
        size="block"
        aria-label="搜索全市场标的"
        placeholder="输入名称或代码，如「贵州茅台」「600519」"
      />
      <p v-if="searching" class="aad-empty">搜索中…</p>
      <p v-else-if="keyword.trim() && !searchResults.length" class="aad-empty">
        没有找到匹配的标的。
      </p>
      <el-scrollbar v-else max-height="260px">
        <ul class="aad-list">
          <li v-for="item in searchResults" :key="item.symbol">
            <button
              type="button"
              class="aad-row"
              :class="{ 'is-picked': isPickedMarket(item.symbol) }"
              :aria-pressed="isPickedMarket(item.symbol)"
              @click="pickMarket(item.symbol)"
            >
              <span class="aad-row__main">
                <span class="aad-row__name">{{ item.name }}</span>
                <span class="aad-row__symbol">{{ item.symbol }}</span>
              </span>
              <span class="aad-row__quote">
                {{ item.symbol === "" ? "" : "加入自选并设置" }}
              </span>
            </button>
          </li>
        </ul>
      </el-scrollbar>
      <p class="aad-tip">
        全市场标的会先加入你的自选（提醒规则挂在自选标的上）。
      </p>
    </template>

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button
        type="primary"
        :disabled="!selected || quotaFull"
        :loading="saving"
        @click="confirm"
      >
        去设置
      </el-button>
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

.aad-row {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: var(--space-2) var(--space-compact);
  font: inherit;
  text-align: left;
  cursor: pointer;
  background-color: transparent;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  transition:
    background-color 150ms ease,
    border-color 150ms ease;
}

.aad-row:hover {
  background-color: var(--bg-hover);
}

.aad-row.is-picked {
  background-color: var(--brand-100);
  border-color: var(--brand-400);
}

.aad-row__main {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  min-width: 0;
}

.aad-row__name {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.aad-row__symbol {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.aad-row__quote {
  flex-shrink: 0;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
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
</style>
