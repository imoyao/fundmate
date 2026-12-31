<!--
  统一产品对比页（#1969 · PR #1971 · 遵循 frontend/design.md）。

  一套框架、三个品类：PageHeaderBar（一层页头）→ 标的槽位行 → 口径条（SegmentedControl）
  → 归一化走势（--cat-01..08）→ 指标对比块（.detail-table 稠密阅读表 + matrix）。
  品类差别只在服务端下发的 blocks[]；逐项「优 / 接近」读服务端 verdict，
  不做总分、不做胜出项数（沿用 D112）。

  §10 起：添加标的不再跳自选，改页内搜索弹层；右侧锚点导航；加载骨架与真实页同构；
  槽位行 / TOC 拆成子组件。#4305 起：缺快照标的「准备中」骨架 + 局部轮询（见 useComparePending）。
-->
<template>
  <div ref="navContainer" class="compare-page">
    <PageHeaderBar
      :title="`${COMPARE_KIND_LABELS[kind]}对比`"
      :subtitle="result?.as_of ? `截至 ${result.as_of}` : ''"
    >
      <template #action>
        <PageTocMenu
          v-if="navItems.length > 1"
          :items="navItems"
          :active-id="activeNavId"
          @navigate="goToNav"
        />
        <BasisTip :text="BASIS_TIP" />
        <el-button size="small" text @click="onShare">分享链接</el-button>
      </template>
    </PageHeaderBar>

    <!-- 品类切换：SegmentedControl 唯一实现 -->
    <div class="compare-page__kinds">
      <SegmentedControl
        :model-value="kind"
        :options="KIND_OPTIONS"
        size="small"
        aria-label="对比品类"
        @update:model-value="onKindChange"
      />
    </div>

    <PageSkeleton v-if="loading" :cards="1" :chart-cols="1" :table-rows="5" />

    <CardBlock v-else-if="loadError" class="compare-page__state">
      <ErrorState
        kind="error"
        message="对比数据加载失败"
        hint="可能是网络或服务异常，请重试"
        @retry="load"
      />
    </CardBlock>

    <CardBlock
      v-else-if="symbols.length < COMPARE_MIN"
      class="compare-page__state"
    >
      <p class="compare-page__empty-title">
        再选 1 个{{ COMPARE_KIND_LABELS[kind] }}就能对比
      </p>
      <p class="compare-page__empty-hint">
        页内搜索直接加入，最少 2 个、最多 {{ limit }} 个。
      </p>
      <el-button type="primary" size="small" @click="addOpen = true">
        添加标的
      </el-button>
    </CardBlock>

    <template v-else-if="result">
      <!-- 标的槽位行：色点 + 名称 + 代码/公司 + 移除 -->
      <div class="compare-page__card">
        <CompareSlots
          :columns="result.columns"
          :limit="limit"
          @remove="onRemove"
          @add="addOpen = true"
        />
      </div>

      <!-- 口径条：区间 SegmentedControl + 口径说明（进 BasisTip，不铺正文） -->
      <div class="compare-page__card compare-basisbar">
        <SegmentedControl
          :model-value="range"
          :options="RANGE_OPTIONS"
          size="small"
          aria-label="对比区间"
          @update:model-value="onRangeChange"
        />
        <span class="compare-basisbar__basis">
          {{
            result.basis === "percentile" ? "跨类 · 风险看同类分位" : "同类直比"
          }}
          <BasisTip :text="BASIS_TIP" />
        </span>
        <span v-if="trendLoading" class="compare-basisbar__loading">
          走势更新中…
        </span>
        <span v-if="result.as_of" class="compare-basisbar__asof">
          数据截至 {{ result.as_of }}
        </span>
      </div>

      <!-- 准备中提示（#4305）：缺快照标的已派发后台回填，出数后自动展示 -->
      <SoftBanner
        v-if="pendingIndices.length"
        variant="info"
        icon="ep:loading"
        class="compare-page__pending"
      >
        部分标的的指标正在后台准备，出数后自动展示
      </SoftBanner>

      <!-- 归一化走势：服务端已归一到 100，一图只回答一个问题 -->
      <CompareTrendCard v-if="showTrend" id="nav-trend" :result="result" />

      <!-- 指标区：页级吸顶条与表格共享 --compare-label-col + 等分数据列，
           每列色点名称与下方数据严格对齐；`compare-metrics` 是 sticky 的滚动边界。 -->
      <div class="compare-metrics">
        <div
          class="compare-metrics__sticky"
          :style="{ '--compare-cols': result.columns.length }"
        >
          <span class="compare-metrics__title">
            {{ stickyTitle }}
            <span v-if="isPercentileActive" class="compare-metrics__basis">
              按同类分位比较
            </span>
          </span>
          <span
            v-for="(col, i) in result.columns"
            :key="col.key"
            class="compare-metrics__col"
          >
            <i
              class="compare-metrics__dot"
              :style="{ backgroundColor: `var(${dotToken(i)})` }"
              aria-hidden="true"
            />
            <span class="compare-metrics__name" :title="col.name">
              {{ col.name }}
            </span>
            <span
              v-if="col.representative_name"
              class="compare-metrics__rep"
              :title="col.representative_name"
            >
              {{ col.representative_name }}
            </span>
          </span>
        </div>

        <CompareBlockCard
          v-for="block in result.blocks"
          :id="blockId(block.key)"
          :key="block.key"
          :block="block"
          :columns="result.columns"
          :pending-indices="pendingIndices"
          :timed-out="preparingTimedOut"
        />
      </div>

      <!-- 口径脚注 + 免责，不打分不排序 -->
      <div class="compare-page__foot">
        <p v-for="(caveat, i) in result.caveats || []" :key="i">{{ caveat }}</p>
        <p>{{ result.disclaimer || "客观参考，非投资建议" }}</p>
      </div>
    </template>

    <CompareAddDialog v-model="addOpen" :kind="kind" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import BasisTip from "@/components/BasisTip/index.vue";
import CardBlock from "@/components/CardBlock/index.vue";
import CompareAddDialog from "@/components/CompareAddDialog/index.vue";
import ErrorState from "@/components/ErrorState/index.vue";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import PageSkeleton from "@/components/PageSkeleton/index.vue";
import PageTocMenu from "@/components/PageTocMenu/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import SoftBanner from "@/components/SoftBanner/index.vue";
import {
  getProductCompare,
  getProductCompareTrend,
  type CompareResult
} from "@/api/products/compare";
import {
  useCompareBasket,
  COMPARE_DOT_TOKENS,
  COMPARE_KINDS,
  COMPARE_KIND_LABELS,
  COMPARE_LIMITS,
  COMPARE_MIN,
  kindFromPath,
  type CompareKind
} from "@/composables/compareBasket";
import { usePageNav } from "@/composables/usePageNav";
import {
  COMPARE_RANGES,
  mergeTrendCaveat,
  pendingColumnIndices,
  type CompareRange
} from "./compareModel";
import CompareSlots from "./components/CompareSlots.vue";
import CompareTrendCard from "./components/CompareTrendCard.vue";
import CompareBlockCard from "./components/CompareBlockCard.vue";
import { useComparePending } from "./composables/useComparePending";

defineOptions({ name: "ProductCompare" });

const BASIS_TIP =
  "同一品类才可比：同类直比绝对值，跨类型只比同类分位。逐项标「优 / 接近」，不给总分、不构成投资建议。";

const route = useRoute();
const router = useRouter();
const basket = useCompareBasket();

const KIND_OPTIONS = COMPARE_KINDS.map(kind => ({
  label: COMPARE_KIND_LABELS[kind],
  value: kind
}));
const RANGE_OPTIONS = COMPARE_RANGES.map(r => ({
  label: r.label,
  value: r.value
}));

const kind = computed<CompareKind>(
  () => kindFromPath(route.params.assetType as string) ?? "fund"
);
const limit = computed(
  () => result.value?.limits?.max ?? COMPARE_LIMITS[kind.value]
);
const range = ref<CompareRange>("1Y");
const result = ref<CompareResult | null>(null);
const loading = ref(false);
const loadError = ref(false);
const trendLoading = ref(false);
const addOpen = ref(false);
let trendSeq = 0;
const navContainer = ref<HTMLElement>();

/** URL 优先并回写篮子（链接可分享）；URL 无 symbols 时取当前品类篮子 */
const symbols = computed<string[]>(() => {
  const q = route.query.symbols;
  if (typeof q === "string" && q) {
    return [...new Set(q.split(",").filter(Boolean))].slice(0, limit.value);
  }
  return basket.symbolsOf(kind.value);
});

/** 走势卡与导航用同一判据：有图或有降级原因才占位 */
const showTrend = computed(
  () => !!(result.value?.trend?.available || result.value?.trend?.reason)
);

function blockId(key: string) {
  return `nav-block-${key}`;
}

/** 页内导航复用 usePageNav + PageTocMenu（锚点按 DOM 实序扫描，不另写 scroll-spy） */
function navLabelOf(id: string): string | undefined {
  if (id === "nav-trend") return "走势对比";
  if (!id.startsWith("nav-block-")) return undefined;
  const key = id.slice("nav-block-".length);
  return result.value?.blocks.find(b => b.key === key)?.title;
}

const {
  items: navItems,
  activeId: activeNavId,
  goTo: goToNav
} = usePageNav(navContainer, {
  resolveLabel: navLabelOf,
  rescanOn: [kind, () => result.value?.blocks],
  // 指标区吸顶条约 44px：把导航定位线与跳转落点让出吸顶条高度
  resolveLineOffset: id => (id.startsWith("nav-block-") ? 48 : 0)
});

/** 吸顶条标题与口径徽标跟随当前导航项 */
const stickyTitle = computed(
  () =>
    navItems.value.find(item => item.id === activeNavId.value)?.label ??
    "指标对比"
);
const isPercentileActive = computed(() => {
  if (!activeNavId.value.startsWith("nav-block-") || !result.value)
    return false;
  const key = activeNavId.value.slice("nav-block-".length);
  return (
    result.value.blocks.find(b => b.key === key)?.compare_on === "percentile"
  );
});

function dotToken(index: number) {
  return COMPARE_DOT_TOKENS[index % COMPARE_DOT_TOKENS.length];
}

/** 拉一次对比信封并原位替换 result（load 与「准备中」轮询共用同一条取数路径） */
async function fetchCompare(): Promise<CompareResult | null> {
  const res = await getProductCompare({
    type: kind.value,
    symbols: symbols.value,
    range: range.value
  });
  result.value = res.data;
  return res.data;
}

async function load() {
  if (symbols.value.length < COMPARE_MIN) {
    result.value = null;
    loadError.value = false;
    return;
  }
  loading.value = true;
  loadError.value = false;
  pending.stop();
  try {
    pending.sync(await fetchCompare());
  } catch {
    result.value = null;
    loadError.value = true;
  } finally {
    loading.value = false;
  }
}

const pending = useComparePending(async () => {
  try {
    return await fetchCompare();
  } catch {
    return null;
  }
});
const preparingTimedOut = computed(() => pending.preparingTimedOut.value);
const pendingIndices = computed(() =>
  pendingColumnIndices(result.value?.columns ?? [], pending.pendingKeys.value)
);

function onKindChange(next: CompareKind) {
  void router.push({ name: "ProductCompare", params: { assetType: next } });
}

async function onRangeChange(next: CompareRange) {
  if (next === range.value) return;
  range.value = next;
  const seq = ++trendSeq;
  trendLoading.value = true;
  try {
    const res = await getProductCompareTrend({
      type: kind.value,
      symbols: symbols.value,
      range: next
    });
    if (seq !== trendSeq || !result.value) return;
    result.value = {
      ...result.value,
      trend: res.data.trend,
      caveats: mergeTrendCaveat(result.value.caveats, res.data.caveat)
    };
  } catch {
    ElMessage.warning("走势更新失败，请重试");
  } finally {
    if (seq === trendSeq) trendLoading.value = false;
  }
}

function onRemove(symbol: string) {
  basket.remove(kind.value, symbol);
  const rest = symbols.value.filter(s => s !== symbol);
  void router.replace({
    name: "ProductCompare",
    params: { assetType: kind.value },
    query: rest.length ? { symbols: rest.join(",") } : {}
  });
}

async function onShare() {
  const url = window.location.href;
  try {
    await navigator.clipboard.writeText(url);
    ElMessage.success("对比链接已复制");
  } catch {
    ElMessage.info(url);
  }
}

onMounted(() => void basket.load());
watch(
  () => [kind.value, symbols.value.join(",")],
  () => void load(),
  { immediate: true }
);
</script>

<style scoped lang="scss" src="./compare-page.scss"></style>
