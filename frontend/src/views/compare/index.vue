<!--
  统一产品对比页（#1969 · PR #1971 · 遵循 frontend/design.md）。

  一套框架、三个品类：PageHeaderBar（一层页头）→ 标的槽位行 → 口径条（SegmentedControl）
  → 归一化走势（--chart-01..08）→ 指标对比块（.detail-table 稠密阅读表 + matrix）。
  品类差别只在服务端下发的 blocks[]；逐项「优 / 接近」读服务端 verdict，
  不做总分、不做胜出项数（沿用 D112）。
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

    <CardBlock v-if="loading" class="compare-page__state">
      <PageSkeleton :cards="1" :chart-cols="1" :table-rows="6" />
    </CardBlock>

    <CardBlock v-else-if="loadError" class="compare-page__state">
      <ErrorState
        kind="error"
        message="对比数据加载失败"
        hint="可能是网络或服务异常，请重试"
        @retry="load"
      />
    </CardBlock>

    <CardBlock v-else-if="symbols.length < COMPARE_MIN" class="compare-page__state">
      <p class="compare-page__empty-title">再选 1 个{{ COMPARE_KIND_LABELS[kind] }}就能对比</p>
      <p class="compare-page__empty-hint">
        从详情页、自选行或搜索结果点「对比」加入，最少 2 个、最多 {{ limit }} 个。
      </p>
      <el-button type="primary" size="small" @click="goWatchlist">去自选挑选</el-button>
    </CardBlock>

    <template v-else-if="result">
      <!-- 标的槽位行：色点 + 名称 + 代码/类型 + 移除 -->
      <div class="compare-page__card">
        <div class="compare-slots">
          <div v-for="(col, i) in result.columns" :key="col.key" class="compare-slot">
            <div class="compare-slot__top">
              <i
                class="compare-slot__dot"
                :style="{ backgroundColor: `var(${dotToken(i)})` }"
              />
              <span class="compare-slot__name" :title="col.name">{{ col.name }}</span>
              <button
                type="button"
                class="compare-slot__remove"
                :aria-label="`移出 ${col.name}`"
                @click="onRemove(col.key)"
              >
                <IconifyIconOffline icon="ep:close" />
              </button>
            </div>
            <div class="compare-slot__meta">
              <span>{{ col.code || col.key }}</span>
              <span v-if="col.type_label">· {{ col.type_label }}</span>
            </div>
          </div>
          <button
            v-if="result.columns.length < limit"
            type="button"
            class="compare-slot compare-slot--add"
            @click="goWatchlist"
          >
            <IconifyIconOffline icon="ep:plus" />
            添加标的
          </button>
        </div>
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
          {{ result.basis === "percentile" ? "同类分位" : "同类直比" }}
          <BasisTip :text="BASIS_TIP" />
        </span>
        <span v-if="result.as_of" class="compare-basisbar__asof">
          数据截至 {{ result.as_of }}
        </span>
      </div>

      <!-- 归一化走势：服务端已归一到 100，一图只回答一个问题 -->
      <CardBlock v-if="geometry || result.trend?.reason" class="compare-page__section">
        <SectionHeader
          title="走势对比"
          info="区间起点归一到 100，纵轴为相对点位；仅比较相对涨跌，不比较绝对净值。"
        />
        <p v-if="!geometry" class="compare-page__caveat">{{ result.trend.reason }}</p>
        <svg
          class="compare-chart"
          :viewBox="`0 0 ${geometry.width} ${geometry.height}`"
          role="img"
          aria-label="归一化走势对比图"
          preserveAspectRatio="none"
        >
          <line
            v-if="baseline != null"
            x1="8"
            :x2="geometry.width - 8"
            :y1="baseline"
            :y2="baseline"
            stroke="var(--border-default)"
            stroke-dasharray="4 4"
          />
          <path
            v-for="line in geometry.lines"
            :key="line.key"
            :d="line.d"
            fill="none"
            :stroke="line.colorVar"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </svg>
        <div class="compare-legend">
          <span v-for="(col, i) in result.columns" :key="col.key" class="compare-legend__item">
            <i
              class="compare-legend__dot"
              :style="{ backgroundColor: `var(${dotToken(i)})` }"
            />
            {{ col.name }}
          </span>
        </div>
      </CardBlock>

      <!-- 指标对比块：服务端下发 blocks，前端只有一套渲染器 -->
      <CardBlock
        v-for="block in result.blocks"
        :key="block.key"
        class="compare-page__section"
      >
        <SectionHeader :title="block.title" :info="blockHint(block)" />
        <div v-if="block.layout === 'matrix'" class="compare-scrollx">
          <table class="detail-table detail-table--fixed compare-matrix">
            <thead>
              <tr>
                <th scope="col">{{ block.title }}</th>
                <th
                  v-for="(label, i) in block.labels || []"
                  :key="i"
                  scope="col"
                  class="detail-table__num"
                >
                  {{ label }}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(label, r) in block.labels || []" :key="r">
                <th scope="row">{{ label }}</th>
                <td
                  v-for="(cell, c) in block.cells?.[r] || []"
                  :key="c"
                  class="detail-table__num"
                >
                  {{ cell == null ? "—" : formatCompareValue(cell, "%") }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="compare-scrollx">
          <table class="detail-table detail-table--fixed compare-table">
            <thead>
              <tr>
                <th scope="col">指标</th>
                <th
                  v-for="col in result.columns"
                  :key="col.key"
                  scope="col"
                  class="detail-table__num"
                >
                  {{ col.name }}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in block.rows || []" :key="row.key">
                <th scope="row">
                  {{ row.label }}
                  <BasisTip v-if="row.tip" :text="row.tip" />
                </th>
                <td
                  v-for="(value, i) in row.values"
                  :key="i"
                  class="detail-table__num"
                  :class="{
                    'is-best': verdictOf(row, i) === 'best',
                    'is-close': verdictOf(row, i) === 'close'
                  }"
                >
                  <span>{{ formatCompareValue(value, row.unit) }}</span>
                  <span v-if="verdictOf(row, i) === 'best'" class="compare-verdict">
                    优
                  </span>
                  <span v-else-if="verdictOf(row, i) === 'close'" class="compare-verdict">
                    接近
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="block.caveats?.length" class="compare-page__caveats">
          <p v-for="(caveat, i) in block.caveats" :key="i">{{ caveat }}</p>
        </div>
      </CardBlock>

      <!-- 口径脚注 + 免责，不打分不排序 -->
      <div class="compare-page__foot">
        <p v-for="(caveat, i) in result.caveats || []" :key="i">{{ caveat }}</p>
        <p>{{ result.disclaimer || "客观参考，非投资建议" }}</p>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { Icon as IconifyIconOffline } from "@iconify/vue";
import BasisTip from "@/components/BasisTip/index.vue";
import CardBlock from "@/components/CardBlock/index.vue";
import ErrorState from "@/components/ErrorState/index.vue";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import PageSkeleton from "@/components/PageSkeleton/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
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
  baselineY,
  blockHint,
  buildTrendGeometry,
  formatCompareValue,
  verdictOf,
  type CompareRange
} from "./compareModel";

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
const RANGE_OPTIONS = COMPARE_RANGES.map(r => ({ label: r.label, value: r.value }));

const kind = computed<CompareKind>(() => kindFromPath(route.params.assetType as string) ?? "fund");
const limit = computed(() => result.value?.limits?.max ?? COMPARE_LIMITS[kind.value]);
const range = ref<CompareRange>("1Y");
const result = ref<CompareResult | null>(null);
const loading = ref(false);
const loadError = ref(false);

/** URL 优先并回写篮子（链接可分享）；URL 无 symbols 时取当前品类篮子 */
const symbols = computed<string[]>(() => {
  const q = route.query.symbols;
  if (typeof q === "string" && q) {
    return [...new Set(q.split(",").filter(Boolean))].slice(0, limit.value);
  }
  return basket.symbolsOf(kind.value);
});

const geometry = computed(() =>
  result.value ? buildTrendGeometry(result.value, COMPARE_DOT_TOKENS) : null
);
const baseline = computed(() => (geometry.value ? baselineY(geometry.value) : null));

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

function goWatchlist() {
  void router.push("/watchlist");
}

onMounted(() => void basket.load());
watch(
  () => [kind.value, symbols.value.join(","), range.value],
  () => void load(),
  { immediate: true }
);
</script>

<style scoped lang="scss">
/* 交互元素键盘焦点：design.md 双环 --focus-ring */
.compare-slot__remove:focus-visible,
.compare-slot--add:focus-visible,
.compare-dock__remove:focus-visible,
.compare-toggle:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}

@use "@/style/breakpoints" as bp;

.compare-page {
  padding: 0 var(--space-standard) var(--space-loose);
  font-variant-numeric: tabular-nums;

  @include bp.below("md") {
    padding: 0 var(--space-compact) var(--space-loose);
  }
}

.compare-page__kinds {
  display: flex;
  justify-content: flex-start;
  margin-bottom: var(--space-compact);
}

.compare-page__section {
  margin-bottom: var(--space-compact);
}

.compare-page__card {
  margin-bottom: var(--space-compact);
  padding: var(--space-compact);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-raised);
}

.compare-page__state {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  align-items: center;
  padding: var(--space-loose) var(--space-compact);
  text-align: center;
}

.compare-page__empty-title {
  font-size: var(--text-heading);
  font-weight: 600;
  color: var(--text-primary);
}

.compare-page__empty-hint {
  font-size: var(--text-small);
  color: var(--text-secondary);
}

/* 标的槽位行 */
.compare-slots {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: minmax(160px, 1fr);
  gap: var(--space-2);
  overflow-x: auto;
}

.compare-slot {
  min-width: 0;
  padding: var(--space-2);
  background-color: var(--bg-subtle);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.compare-slot__top {
  display: flex;
  gap: var(--space-1);
  align-items: center;
}

.compare-slot__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex: none;
}

.compare-slot__name {
  min-width: 0;
  overflow: hidden;
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.compare-slot__remove {
  display: inline-flex;
  align-items: center;
  margin-left: auto;
  padding: 0;
  color: var(--text-tertiary-ink);
  cursor: pointer;
  background: none;
  border: none;
  transition: color 150ms ease;
}

.compare-slot__remove:hover {
  color: var(--brand-700);
}

.compare-slot__meta {
  display: flex;
  gap: var(--space-1);
  padding-left: 14px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.compare-slot--add {
  display: flex;
  gap: var(--space-1);
  align-items: center;
  justify-content: center;
  color: var(--text-secondary);
  cursor: pointer;
  background-color: transparent;
  border-style: dashed;
  border-color: var(--border-default);
  transition:
    color 150ms ease,
    border-color 150ms ease,
    background-color 150ms ease;
}

.compare-slot--add:hover {
  color: var(--brand-700);
  background-color: var(--brand-100);
  border-color: var(--brand-400);
}

/* 口径条 */
.compare-basisbar {
  display: flex;
  gap: var(--space-compact);
  align-items: center;
  flex-wrap: wrap;
  padding: var(--space-2) var(--space-compact);
}

.compare-basisbar__basis,
.compare-basisbar__asof {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.compare-basisbar__asof {
  margin-left: auto;
}

/* 走势图 */
.compare-chart {
  display: block;
  width: 100%;
  height: 210px;
}

.compare-legend {
  display: flex;
  gap: var(--space-3);
  flex-wrap: wrap;
  margin-top: var(--space-2);
}

.compare-legend__item {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.compare-legend__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

/* 表格 */
.compare-scrollx {
  overflow-x: auto;
}

.compare-table th,
.compare-table td,
.compare-matrix th,
.compare-matrix td {
  white-space: nowrap;
}

.compare-table .is-best {
  font-weight: 600;
  color: var(--color-rise-ink);
}

.compare-table .is-close {
  color: var(--text-primary);
}

.compare-verdict {
  display: inline-block;
  margin-left: var(--space-1);
  padding: 0 5px;
  font-size: 11px;
  font-weight: 400;
  border-radius: var(--radius-pill);
}

.is-best .compare-verdict {
  color: var(--color-rise-ink);
  background-color: var(--brand-100);
}

.is-close .compare-verdict {
  color: var(--text-tertiary-ink);
  background-color: var(--bg-subtle);
}

.compare-page__foot {
  padding: var(--space-compact);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  text-align: center;
}
.compare-page__caveats,
.compare-page__caveat {
  margin-top: var(--space-compact);
  color: var(--text-tertiary-ink);
  font-size: 12px;
  line-height: 1.6;
}

.compare-page__caveats p {
  margin: 0;
}
</style>
