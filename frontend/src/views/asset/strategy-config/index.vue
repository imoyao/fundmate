<!--
  策略配置页（/asset/strategies）：管理看板——越线概览 → 目标配比 + 行为画像 7:5 工作区 → 策略诊断信号台。
  作用域只影响目标配比；诊断卡与行为画像是家庭级引擎口径，不随作用域切换（#2595 形态）。
  组合/标签的「分组」辨析已下线，详见 docs/design/navigation-ia.md 与 git 历史。
-->
<template>
  <div
    class="strategy-config-page min-h-full"
    :style="{ backgroundColor: 'var(--bg-page)' }"
  >
    <PageHeaderBar
      title="策略配置"
      subtitle="给持仓定目标配比，再看它有没有被守住"
    >
      <template #action>
        <div v-if="portfolioOptions.length > 0" class="strategy-scope">
          <span class="strategy-scope__label">配置作用域</span>
          <el-select
            :model-value="scopeValue"
            class="strategy-scope__select"
            @update:model-value="onScopeChange"
          >
            <el-option label="家庭（默认）" :value="0" />
            <el-option
              v-for="p in portfolioOptions"
              :key="p.id"
              :label="p.name"
              :value="p.id"
            />
          </el-select>
        </div>
        <el-button :loading="loadingAll" @click="reloadAll">
          <IconifyIconOffline icon="ep:refresh" class="mr-1" /> 刷新
        </el-button>
      </template>
    </PageHeaderBar>

    <div class="strategy-config-shell">
      <!-- 越线概览：只消费作用域级目标配比；加载 / 失败 / 无持仓时不渲染 -->
      <AllocationOverview :data="allocation" :loading="allocationLoading" />

      <!-- 7:5 工作区：左目标配比（随作用域），右行为画像（家庭级全量） -->
      <div class="strategy-config__work">
        <AllocationTargetCard
          :data="allocation"
          :loading="allocationLoading"
          :error="allocationError"
          :saving="allocationSaving"
          :reminder-refreshing="reminderRefreshing"
          :scope-hint="scopeHint"
          hide-footnote
          @save="saveTargets"
          @refresh-reminders="refreshReminders"
          @retry="loadAllocation"
        />
        <BehaviorProfileCard
          :behavior="behavior"
          :loading="behaviorLoading"
          :error="behaviorError"
        />
      </div>

      <div class="strategy-config__signals">
        <!-- 家庭级口径必须写在卡外：卡片自己的 ⓘ 讲的是「规则怎么跑」，
             而不是「这份数据覆盖了谁」——后者决定用户能否拿它下判断。 -->
        <p class="strategy-config__scope-note">
          策略诊断与行为画像是<strong>家庭级</strong>口径：都在全部持仓上跑，
          不随上方作用域切换。要看单个组合的结构，请进该组合详情页。
        </p>

        <StrategyDiagnosisCard
          :diagnosis="diagnosis"
          :behavior="behavior"
          :strategies="strategies"
          :visible-items="visibleItems"
          :selected-codes="selectedStrategyCodes"
          :status="statusFilter"
          :loading="diagnosisLoading"
          :error="diagnosisError"
          :focus-note="focusMessage"
          :highlight-symbol="highlightSymbol"
          @retry="loadDiagnosis"
          @strategy-change="onStrategyChange"
          @status-change="onStatusChange"
          @reset-filters="resetFilters"
          @clear-focus="clearFocus"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 策略配置页（原「策略分析」页的落点，2026-11-30）。
 *
 * 页面只做编排：看板区块 + 页头作用域选择器。取数、编辑态、失败态分别由
 * `useStrategyConfig` 与各区块组件自己承担（页面规模门禁 #980）。
 */
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { IconifyIconOffline } from "@/components/ReIcon";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import { getPortfolios, type PortfolioItem } from "@/api/portfolio";
import AllocationOverview from "./components/AllocationOverview.vue";
import AllocationTargetCard from "./components/AllocationTargetCard.vue";
import BehaviorProfileCard from "./components/BehaviorProfileCard.vue";
import StrategyDiagnosisCard from "./components/StrategyDiagnosisCard.vue";
import {
  focusNote,
  parseFocusQuery,
  strategyName
} from "./components/diagnosisModel";
import {
  useAllocationTargets,
  useStrategyDiagnosis
} from "./useStrategyConfig";

defineOptions({ name: "StrategyConfig" });

const route = useRoute();
const router = useRouter();

/**
 * 深链焦点（#3557）：站内消息点进来时带 `?symbol=&strategy=`。
 *
 * 为什么焦点放在页面这一层而不是 composable 里：它有两个来源——URL（首次进入、
 * 以及页面已打开时再点一条消息）与用户动作（「查看全部」清空）。`useRoute` 只有在
 * 组件里调用才是响应式的，composable 里拿不到「同一路由参数变了」这个事件。
 */
const focus = ref(parseFocusQuery(route.query));

/** 0 = 家庭级（后端用 `portfolio_id` 缺省表达）；组合 id 原样透传 */
const scopeValue = ref(0);
const portfolioId = computed<number | null>(() =>
  scopeValue.value > 0 ? scopeValue.value : null
);

const portfolioOptions = ref<PortfolioItem[]>([]);
const loadingAll = ref(false);

const {
  allocation,
  allocationLoading,
  allocationError,
  allocationSaving,
  reminderRefreshing,
  loadAllocation,
  saveTargets,
  refreshReminders
} = useAllocationTargets(portfolioId);

const {
  diagnosis,
  behavior,
  strategies,
  diagnosisLoading,
  diagnosisError,
  behaviorError,
  selectedStrategyCodes,
  statusFilter,
  visibleItems,
  focusStrategy,
  highlightSymbol,
  loadDiagnosis,
  onStrategyChange,
  onStatusChange,
  resetFilters
} = useStrategyDiagnosis(focus);

/** 行为画像只在首次（还没有数据）时显示加载态；策略筛选重取诊断不切回加载态 */
const behaviorLoading = computed(
  () => diagnosisLoading.value && !behavior.value
);

/** 提示条里的策略名：注册表里有就用中文名，没有就原样显示 code（不猜） */
const focusStrategyLabel = computed(() =>
  strategyName(strategies.value, focusStrategy.value ?? "")
);

/**
 * 焦点标的是否真的在渲染出来的列表里。
 *
 * 用 `visibleItems`（已过节流与状态档）而不是 `diagnosis.items`：
 * 用户看到的是前者，判断「他在页面上能不能找到这一行」必须以它为准。
 */
const hasFocusedRow = computed(() => {
  const symbol = highlightSymbol.value;
  if (!symbol) return true;
  return visibleItems.value.some(item => item.symbol === symbol);
});

/** 提示条文案（null = 不是深链进入，不渲染） */
const focusMessage = computed(() =>
  focusNote(focus.value, focusStrategyLabel.value, hasFocusedRow.value)
);

/**
 * 深链出口（#3557）：筛选回全量、焦点清空，地址栏一并去掉 query。
 *
 * 只清筛选不清 URL，会让用户刷新后又落回被筛过的视图——「我明明点了查看全部」。
 */
function clearFocus() {
  resetFilters();
  if (Object.keys(route.query).length > 0) {
    void router.replace({ path: route.path, query: {} });
  }
}

/**
 * 页面已打开时再点一条消息 ⇒ 只变了 query，组件不会重建。
 * 按「解析结果是否变化」判断，避免 `replace` 清 query 后自己触发一次多余重载
 * （那会把刚拉到的全量结果再拉一遍，真库上这一下要读遍持仓净值序列）。
 */
watch(
  () => route.query,
  next => {
    const parsed = parseFocusQuery(next);
    if (JSON.stringify(parsed) === JSON.stringify(focus.value)) return;
    focus.value = parsed;
    void loadDiagnosis();
  }
);

const currentPortfolioName = computed(
  () => portfolioOptions.value.find(p => p.id === scopeValue.value)?.name ?? ""
);

const scopeHint = computed(() =>
  scopeValue.value > 0
    ? `当前为「${currentPortfolioName.value}」的组合目标，与家庭默认那套互不覆盖`
    : "家庭默认目标：未单独设目标的组合继承这一套"
);

/**
 * 切作用域只重取目标配比，**不重取诊断**——诊断是家庭级口径，
 * 与作用域无关；跟着重取只会让人以为它变了。
 */
function onScopeChange(value: number) {
  scopeValue.value = value;
  void loadAllocation();
}

async function loadPortfolios() {
  try {
    const res = await getPortfolios();
    portfolioOptions.value = res?.data ?? [];
  } catch (e) {
    // 组合清单只服务作用域下拉：失败就退化为「只有家庭档」，不该让整页失败
    console.error("加载组合列表失败", e);
    portfolioOptions.value = [];
  }
}

async function reloadAll() {
  loadingAll.value = true;
  try {
    await Promise.all([loadPortfolios(), loadAllocation(), loadDiagnosis()]);
  } finally {
    loadingAll.value = false;
  }
}

onMounted(() => {
  void reloadAll();
});
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.strategy-config-page {
  padding-bottom: var(--space-section);
}

/* 与 PageHeaderBar 同宽同内边距（#1501 / #1506），保证页头与内容左边缘对齐 */
.strategy-config-shell {
  display: flex;
  flex-direction: column;
  gap: var(--space-standard);
  max-width: var(--layout-content-width);
  padding: 0 var(--space-standard);
  margin: 0 auto;
}

.strategy-scope {
  display: flex;
  gap: var(--space-2);
  align-items: center;

  &__label {
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
    white-space: nowrap;
  }

  &__select {
    width: 200px;

    @include bp.below("md") {
      width: 140px;
    }
  }
}

/* 主工作区 7:5：目标配比占主，行为画像陪衬；窄于 lg 折成单列 */
.strategy-config__work {
  display: grid;
  grid-template-columns: minmax(0, 7fr) minmax(0, 5fr);
  gap: var(--space-standard);
  align-items: start;

  @include bp.below("lg") {
    grid-template-columns: minmax(0, 1fr);
  }
}

.strategy-config__signals {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

/* 口径注记：强调「家庭级」三个字，但不抢区块标题的层级 */
.strategy-config__scope-note {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);

  strong {
    font-weight: 500;
    color: var(--text-secondary);
  }
}
</style>
