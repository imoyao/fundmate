<template>
  <!--
    配置重复基金的「重叠度分析」结构化对比抽屉（重设计 #3702）。
    从裸数值表改成对决式：每行先按指标含义标方向，再用条长表达谁更优——
    用户不必自己比大小，差得少的直接标「接近」，不硬选边。
    仍不出「卖 A 留 B」强结论：这些都是客观指标，处置权在用户。
  -->
  <el-drawer
    :model-value="modelValue"
    direction="rtl"
    size="min(680px, 92vw)"
    :with-header="false"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="fund-compare">
      <div class="fund-compare__head">
        <h2 class="fund-compare__title">重叠度分析</h2>
        <div class="fund-compare__head-acts">
          <el-button text size="small" @click="goComparePage"
            >在对比页打开</el-button
          >
          <el-button text size="small" aria-label="关闭对比" @click="close"
            >关闭</el-button
          >
        </div>
      </div>

      <div class="fund-compare__versus">
        <div class="fund-compare__side">
          <p class="fund-compare__side-name">{{ pair.fund_name_a }}</p>
        </div>
        <span class="fund-compare__vs">VS</span>
        <div class="fund-compare__side fund-compare__side--right">
          <p class="fund-compare__side-name">{{ pair.fund_name_b }}</p>
        </div>
      </div>

      <p class="fund-compare__amount">
        <span class="fund-compare__amount-label"
          >重复投入金额 · 处置优先级第一排序键</span
        >
        <span class="fund-compare__amount-value">
          {{ formatAmountCents(pair.overlap_amount_cents) }}
        </span>
      </p>

      <p v-if="loading" class="fund-compare__hint" role="status">
        对比数据加载中…
      </p>
      <div v-else-if="error" class="fund-compare__error" role="alert">
        <span>对比数据暂时取不到，请重试</span>
        <el-button text size="small" @click="load">重试</el-button>
      </div>

      <template v-else-if="data">
        <!-- 准备中提示（#4331）：缺快照基金已派发后台回填，出数后自动展示 -->
        <SoftBanner
          v-if="pendingIndices.length"
          variant="info"
          icon="ep:loading"
          class="fund-compare__pending"
        >
          部分标的的指标正在后台准备，出数后自动展示
        </SoftBanner>

        <p class="fund-compare__basis" :class="basisTone">
          {{
            data.comparison_basis === "absolute"
              ? "同类基金 · 可直接比绝对值；条越长＝该项越优"
              : "跨基金类型 · 只比同类分位；条越长＝该项越优"
          }}
        </p>

        <section
          v-for="group in METRIC_GROUPS"
          :key="group.title"
          class="fund-compare__group"
        >
          <h3 class="fund-compare__group-title">
            {{ group.title }}
            <span v-if="group.hint" class="fund-compare__group-hint"
              >· {{ group.hint }}</span
            >
          </h3>
          <div
            v-for="row in group.rows"
            :key="row.key"
            class="fund-compare__row"
          >
            <div class="fund-compare__metric">
              <span>{{ row.label }}</span>
              <span class="fund-compare__direction">{{
                direction(row.key)
              }}</span>
            </div>
            <div class="fund-compare__duel">
              <span
                class="fund-compare__value fund-compare__value--a"
                :class="verdictClass(row.key, 'a')"
              >
                <!-- 「准备中」缺数格（#4331）：pending 列的 null 先骨架、超时降级文案；
                     非 pending 列的 null 仍走下方「—」 -->
                <span
                  v-if="cellPending(0, row.key)"
                  class="fund-compare__cell-pending"
                  :class="{ 'is-timed-out': preparingTimedOut }"
                  :aria-label="preparingTimedOut ? '数据准备中' : '骨架屏'"
                  >{{ preparingTimedOut ? "准备中" : "" }}</span
                >
                <template v-else>{{ cellValue(0, row) }}</template>
              </span>
              <span class="fund-compare__bar-side fund-compare__bar-side--a">
                <span
                  class="fund-compare__bar"
                  :class="barClass(row.key, 'a')"
                  :style="{ width: barWidth(row.key, 'a') }"
                />
              </span>
              <span class="fund-compare__axis" />
              <span class="fund-compare__bar-side fund-compare__bar-side--b">
                <span
                  class="fund-compare__bar"
                  :class="barClass(row.key, 'b')"
                  :style="{ width: barWidth(row.key, 'b') }"
                />
              </span>
              <span
                class="fund-compare__value fund-compare__value--b"
                :class="verdictClass(row.key, 'b')"
              >
                <span
                  v-if="cellPending(1, row.key)"
                  class="fund-compare__cell-pending"
                  :class="{ 'is-timed-out': preparingTimedOut }"
                  :aria-label="preparingTimedOut ? '数据准备中' : '骨架屏'"
                  >{{ preparingTimedOut ? "准备中" : "" }}</span
                >
                <template v-else>{{ cellValue(1, row) }}</template>
              </span>
              <span v-if="verdictLabel(row.key)" class="fund-compare__verdict">
                {{ verdictLabel(row.key) }}
              </span>
            </div>
          </div>
        </section>

        <!-- XIRR 单列：它是「你的持有收益」，取决于买入时点，不参与上面的优劣判定 -->
        <section class="fund-compare__group">
          <h3 class="fund-compare__group-title">
            持有年化 XIRR
            <span class="fund-compare__group-hint">· 不参与优劣对比</span>
          </h3>
          <div class="fund-compare__row">
            <div class="fund-compare__metric">
              <span>你的实际收益</span>
              <span class="fund-compare__direction">取决于买入时点</span>
            </div>
            <div class="fund-compare__duel">
              <span class="fund-compare__value fund-compare__value--a">
                {{ formatCompareXirr(data.funds[0]?.xirr) }}
              </span>
              <span class="fund-compare__bar-side fund-compare__bar-side--a" />
              <span class="fund-compare__axis" />
              <span class="fund-compare__bar-side fund-compare__bar-side--b" />
              <span class="fund-compare__value fund-compare__value--b">
                {{ formatCompareXirr(data.funds[1]?.xirr) }}
              </span>
            </div>
          </div>
        </section>

        <div class="fund-compare__footnote">
          <p v-for="(text, index) in caveatList" :key="index">{{ text }}</p>
          <p v-if="data.xirr_note">{{ data.xirr_note }}</p>
        </div>
      </template>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";
import SoftBanner from "@/components/SoftBanner/index.vue";
import { getFundCompare } from "@/api/holdingOverlap";
import {
  formatAmountCents,
  formatCompareXirr,
  pendingFundIndices,
  type FundCompareData,
  type OverlapPair
} from "./holdingOverlapModel";
import { useFundCompareDuel } from "./useFundCompareDuel";
import { useFundComparePending } from "./composables/useFundComparePending";

defineOptions({ name: "FundCompareDrawer" });

const props = defineProps<{
  modelValue: boolean;
  pair: OverlapPair;
  ledgerId?: number;
  portfolioId?: number;
}>();

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
}>();

const data = ref<FundCompareData | null>(null);
const loading = ref(false);
const error = ref(false);

const router = useRouter();

function buildParams() {
  const params: {
    fund_code_a: string;
    fund_code_b: string;
    ledger_id?: number;
    portfolio_id?: number;
  } = {
    fund_code_a: props.pair.fund_code_a,
    fund_code_b: props.pair.fund_code_b
  };
  if (props.ledgerId != null) params.ledger_id = props.ledgerId;
  if (props.portfolioId != null) params.portfolio_id = props.portfolioId;
  return params;
}

/**
 * 「准备中」局部轮询（#4331）：每 4s 静默重拉并原位替换 data（不闪 loading、
 * 不打整页刷新）；轮询失败保持现状（不动 data、不进 error 态），返回 null 收工。
 */
const pending = useFundComparePending(async () => {
  try {
    const res = await getFundCompare(buildParams());
    data.value = res.data;
    return res.data.metrics_pending ?? [];
  } catch (e) {
    console.error("[fund-compare] 轮询刷新失败", e);
    return null;
  }
});

/** 待准备列下标（后端 pending 粒度是整只基金，按 fund_code 匹配出 0 / 1） */
const pendingIndices = computed(() =>
  pendingFundIndices(data.value?.funds ?? [], pending.pendingCodes.value)
);
const preparingTimedOut = computed(() => pending.preparingTimedOut.value);

const {
  METRIC_GROUPS,
  basisTone,
  caveatList,
  cellPending,
  cellValue,
  direction,
  verdictClass,
  verdictLabel,
  barWidth,
  barClass
} = useFundCompareDuel(data, pendingIndices);

const close = () => emit("update:modelValue", false);

/** 去统一对比页（#1969 D8）：把这对基金带过去，页面回答「客观指标长什么样」 */
function goComparePage() {
  close();
  void router.push({
    name: "ProductCompare",
    params: { assetType: "fund" },
    query: {
      symbols: `${props.pair.fund_code_a},${props.pair.fund_code_b}`
    }
  });
}

const load = async () => {
  loading.value = true;
  error.value = false;
  data.value = null;
  pending.stop();
  try {
    const res = await getFundCompare(buildParams());
    data.value = res.data;
    pending.sync(res.data.metrics_pending);
  } catch (e) {
    console.error("[fund-compare] 对比数据加载失败", e);
    error.value = true;
  } finally {
    loading.value = false;
  }
};

// 抽屉由父组件 `v-if="comparePair"` 在「点开的那一刻」才挂载，挂载时 modelValue 已是 true。
// 非 immediate 的 watch 不会对初值触发，于是首次打开永远停在 `data === null`，
// 只剩抽屉顶部的对决骨架（标题 / VS / 重复投入金额），下面一片空——正是「只有表头」。
// 关闭再打开能恢复正常，是因为那时组件已挂载、modelValue 经历了一次 false→true。
// 用 immediate 让「挂载即已打开」这一次也走 load()。
watch(
  () => props.modelValue,
  open => {
    if (open) void load();
    else pending.stop();
  },
  { immediate: true }
);
/** 换基金对 / 换作用域：按新参数重取并重置待准备态 */
watch(
  () => [props.pair.fund_code_a, props.pair.fund_code_b],
  () => {
    if (props.modelValue) void load();
    else pending.stop();
  }
);
watch(
  () => [props.ledgerId, props.portfolioId],
  () => {
    if (props.modelValue) void load();
  }
);
</script>

<style scoped src="./fundCompare.css"></style>
