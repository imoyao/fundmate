<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import CompareToggle from "@/components/CompareToggle/index.vue";
import { getWatchlistItems } from "@/api/watchlist";
import { getSimilarFunds } from "@/api/funds";
import { getFundPool } from "@/api/fundPool";
import type { ProductResolveResult } from "@/api/products";
import {
  COMPARE_LIMITS,
  COMPARE_MIN,
  useCompareBasket
} from "@/composables/compareBasket";
import {
  COMPARE_CANDIDATE_TABS,
  dedupeCandidates,
  hotFundCandidates,
  recentFundCandidates,
  similarFundCandidates,
  watchlistFundCandidates,
  type CompareCandidate,
  type CompareCandidateCategory
} from "./compareCandidatesModel";
import { readRecentProducts } from "./recentProducts";

/**
 * 详情页「基金对比」预判候选（#1968）。
 *
 * 候选按「自选 / 最近浏览 / 同赛道 / 热门」分类，加入对比复用全站对比篮子
 * （`CompareToggle` + 底部 CompareDock），不另写一套比较逻辑；只并排客观数值，
 * 不排序、不推荐。候选区高度上限 25vh 且内部滚动，不吸顶占半屏。
 */
const props = defineProps<{
  product: ProductResolveResult;
}>();

const router = useRouter();
const basket = useCompareBasket();

const activeCategory = ref<CompareCandidateCategory>("watchlist");
const candidates = ref<CompareCandidate[]>([]);
const loading = ref(false);
const failed = ref(false);
const cache = new Map<CompareCandidateCategory, CompareCandidate[]>();
let token = 0;

const selectedCount = computed(() => basket.countOf("fund"));
const limit = computed(() => COMPARE_LIMITS.fund);
const canCompare = computed(() => selectedCount.value >= COMPARE_MIN);

const TAB_INFO =
  "候选来自你的自选、最近浏览、同赛道相似基金与公开基金池。对比只并排客观数值（同类分位 / 绝对值），不排序、不推荐，也不构成投资建议。";

async function loadCandidates(category: CompareCandidateCategory) {
  const cached = cache.get(category);
  if (cached) {
    candidates.value = cached;
    failed.value = false;
    return;
  }
  const current = ++token;
  loading.value = true;
  failed.value = false;
  try {
    let raw: CompareCandidate[] = [];
    if (category === "watchlist") {
      const res = await getWatchlistItems({
        asset_types: "fund",
        per_page: 50
      });
      raw = watchlistFundCandidates(res.data ?? []);
    } else if (category === "recent") {
      raw = recentFundCandidates(readRecentProducts());
    } else if (category === "similar") {
      const res = await getSimilarFunds(props.product.symbol);
      raw = similarFundCandidates(res.data);
    } else {
      const res = await getFundPool();
      raw = hotFundCandidates(res.data);
    }
    const next = dedupeCandidates(raw, props.product.symbol);
    cache.set(category, next);
    if (current === token) candidates.value = next;
  } catch {
    if (current === token) {
      candidates.value = [];
      failed.value = true;
    }
  } finally {
    if (current === token) loading.value = false;
  }
}

function goCompare(): void {
  if (!canCompare.value) return;
  void router.push({
    name: "ProductCompare",
    params: { assetType: "fund" },
    query: { symbols: basket.symbolsOf("fund").join(",") }
  });
}

watch(
  () => props.product.symbol,
  () => {
    cache.clear();
    candidates.value = [];
    void loadCandidates(activeCategory.value);
  },
  { immediate: true }
);

watch(activeCategory, category => {
  void loadCandidates(category);
});
</script>

<template>
  <CardBlock class="compare-predict">
    <SectionHeader
      title="基金对比"
      :info="TAB_INFO"
      info-label="基金对比候选口径说明"
    >
      <template #action>
        <div class="compare-predict__action">
          <span class="compare-predict__count">
            已选 {{ selectedCount }} / {{ limit }}
          </span>
          <el-button
            type="primary"
            size="small"
            :disabled="!canCompare"
            @click="goCompare"
          >
            {{ canCompare ? "开始对比" : "再选 1 个" }}
          </el-button>
        </div>
      </template>
    </SectionHeader>

    <div class="compare-predict__tabs">
      <SegmentedControl
        v-model="activeCategory"
        :options="[...COMPARE_CANDIDATE_TABS]"
        size="small"
        aria-label="切换对比候选分类"
      />
    </div>

    <p v-if="loading" class="compare-predict__state" role="status">
      正在读取候选…
    </p>
    <p v-else-if="failed" class="compare-predict__state">
      候选暂时取不到，稍后再试
    </p>
    <p v-else-if="!candidates.length" class="compare-predict__state">
      这一类暂无其他可对比的基金
    </p>

    <ul v-else class="compare-predict__list">
      <li
        v-for="item in candidates"
        :key="item.symbol"
        class="compare-predict__row"
      >
        <div class="compare-predict__meta">
          <span class="compare-predict__name" :title="item.name">
            {{ item.name }}
          </span>
          <span class="compare-predict__symbol">{{ item.symbol }}</span>
        </div>
        <CompareToggle kind="fund" :symbol="item.symbol" />
      </li>
    </ul>

    <p class="compare-predict__footnote">
      候选只作并排参考，不排序、不构成投资建议；点击对比后在底部对比栏统一查看。
    </p>
  </CardBlock>
</template>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.compare-predict {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.compare-predict__action {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.compare-predict__count {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.compare-predict__tabs {
  display: flex;
  max-width: 100%;
  overflow-x: auto;
  scrollbar-width: thin;
}

.compare-predict__tabs :deep(.segmented-control) {
  flex: 0 0 auto;
  min-width: max-content;
}

.compare-predict__state {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 候选区高度上限 25vh 且内部滚动：不吸顶、不占半屏（源文章缺陷规避） */
.compare-predict__list {
  display: flex;
  flex-direction: column;
  max-height: 25vh;
  padding: 0;
  margin: 0;
  overflow-y: auto;
  list-style: none;
}

.compare-predict__row {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
  min-height: 40px;
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
}

.compare-predict__row + .compare-predict__row {
  border-top: 1px solid var(--border-light);
}

.compare-predict__row:hover {
  background: var(--bg-hover);
}

.compare-predict__meta {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  min-width: 0;
}

.compare-predict__name {
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  color: var(--text-primary);
  white-space: nowrap;
}

.compare-predict__symbol {
  flex: none;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.compare-predict__footnote {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

@include bp.below("sm") {
  .compare-predict__meta {
    flex-direction: column;
    gap: 0;
  }
}
</style>
