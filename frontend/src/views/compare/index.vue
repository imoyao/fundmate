<!--
  统一产品对比页（#1969 · PR #1971 · 遵循 frontend/design.md）。

  一套框架、三个品类：PageHeaderBar（一层页头）→ 标的槽位行 → 口径条（SegmentedControl）
  → 归一化走势（--cat-01..08）→ 指标对比块（.detail-table 稠密阅读表 + matrix）。
  品类差别只在服务端下发的 blocks[]；逐项「优 / 接近」读服务端 verdict，
  不做总分、不做胜出项数（沿用 D112）。

  §10 起：添加标的不再跳自选，改页内搜索弹层（CompareAddDialog）；右侧锚点导航；
  加载骨架与真实页同构；槽位行 / TOC 拆成子组件，页面本身保持在规模基线以内。
-->
<template>
  <div class="compare-page">
    <PageHeaderBar
      :title="`${COMPARE_KIND_LABELS[kind]}对比`"
      :subtitle="result?.as_of ? `截至 ${result.as_of}` : ''"
    >
      <template #action>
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
        <span v-if="result.as_of" class="compare-basisbar__asof">
          数据截至 {{ result.as_of }}
        </span>
      </div>

      <!-- 归一化走势：服务端已归一到 100，一图只回答一个问题 -->
      <CompareTrendCard v-if="showTrend" id="compare-trend" :result="result" />

      <!-- 指标区：页级吸顶条统一展示当前块标题 + 各列色点名称（§10.3 方案 A），
           因此各表不再重复列名行；`compare-metrics` 作为 sticky 的滚动容器边界。 -->
      <div class="compare-metrics">
        <div class="compare-metrics__sticky">
          <span class="compare-metrics__title">
            {{ stickyTitle }}
          </span>
          <span class="compare-metrics__cols">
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
              <span class="compare-metrics__name">{{ col.name }}</span>
              <span v-if="col.representative_name" class="compare-metrics__rep">
                {{ col.representative_name }}
              </span>
            </span>
          </span>
        </div>

        <CompareBlockCard
          v-for="block in result.blocks"
          :id="blockId(block.key)"
          :key="block.key"
          :block="block"
          :columns="result.columns"
        />
      </div>

      <!-- 口径脚注 + 免责，不打分不排序 -->
      <div class="compare-page__foot">
        <p v-for="(caveat, i) in result.caveats || []" :key="i">{{ caveat }}</p>
        <p>{{ result.disclaimer || "客观参考，非投资建议" }}</p>
      </div>
    </template>

    <CompareToc :items="tocItems" @update:active="activeTocId = $event" />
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
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { getProductCompare, type CompareResult } from "@/api/products/compare";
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
import {
  COMPARE_RANGES,
  type CompareRange,
  type CompareTocItem
} from "./compareModel";
import CompareSlots from "./components/CompareSlots.vue";
import CompareTrendCard from "./components/CompareTrendCard.vue";
import CompareBlockCard from "./components/CompareBlockCard.vue";
import CompareToc from "./components/CompareToc.vue";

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
const addOpen = ref(false);

/** URL 优先并回写篮子（链接可分享）；URL 无 symbols 时取当前品类篮子 */
const symbols = computed<string[]>(() => {
  const q = route.query.symbols;
  if (typeof q === "string" && q) {
    return [...new Set(q.split(",").filter(Boolean))].slice(0, limit.value);
  }
  return basket.symbolsOf(kind.value);
});

/** 走势卡与 TOC 用同一判据：有图或有降级原因才占位 */
const showTrend = computed(
  () => !!(result.value?.trend?.available || result.value?.trend?.reason)
);

function blockId(key: string) {
  return `compare-block-${key}`;
}

const tocItems = computed<CompareTocItem[]>(() => {
  if (!result.value) return [];
  const items: CompareTocItem[] = [];
  if (showTrend.value) items.push({ id: "compare-trend", label: "走势对比" });
  for (const block of result.value.blocks) {
    items.push({ id: blockId(block.key), label: block.title });
  }
  return items;
});

const activeTocId = ref("");
/** 吸顶条标题跟随当前区块（TOC 已在算当前块，复用同一个 active id） */
const stickyTitle = computed(
  () =>
    tocItems.value.find(item => item.id === activeTocId.value)?.label ??
    "指标对比"
);

function dotToken(index: number) {
  return COMPARE_DOT_TOKENS[index % COMPARE_DOT_TOKENS.length];
}

async function load() {
  if (symbols.value.length < COMPARE_MIN) {
    result.value = null;
    loadError.value = false;
    return;
  }
  loading.value = true;
  loadError.value = false;
  try {
    const res = await getProductCompare({
      type: kind.value,
      symbols: symbols.value,
      range: range.value
    });
    result.value = res.data;
  } catch {
    result.value = null;
    loadError.value = true;
  } finally {
    loading.value = false;
  }
}

function onKindChange(next: CompareKind) {
  void router.push({ name: "ProductCompare", params: { assetType: next } });
}

function onRangeChange(next: CompareRange) {
  range.value = next;
  void load();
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
  () => [kind.value, symbols.value.join(","), range.value],
  () => void load(),
  { immediate: true }
);
</script>

<style scoped lang="scss" src="./compare-page.scss"></style>
