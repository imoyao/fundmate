<template>
  <!--
    策略诊断卡（#2224 / #2225）：规则触发的客观状态 + 行为反推画像。

    **四态优先级**（PRD 6.6，不得混用）：
    加载中 → 加载失败（+重试）→ 还没有持仓 → 筛选后无匹配（+重置筛选）→ 列表。

    第三与第四态必须分开：「筛选到空」显示「还没有持仓」会让用户以为自己的持仓丢了。
    请求由页面数据层 `useStrategyDiagnosis` 承担，本组件只做分派与布局。
  -->
  <div class="diagnosis-card">
    <SectionHeader
      title="策略诊断"
      info="诊断由既定的规则对已有行情自动跑出，描述的是「哪条规则此刻成立」，不是操作建议。行为画像只统计你自己的历史交易。"
      info-label="策略诊断口径说明"
    />

    <CardBlock>
      <!-- ① 加载中 -->
      <p v-if="loading" class="diagnosis-card__hint" role="status">
        {{ EMPTY_TEXTS.loading }}
      </p>

      <!-- ② 失败态：不显示 0 / 空列表，避免被读成「没有信号」 -->
      <div v-else-if="error" class="diagnosis-card__error" role="alert">
        <span class="diagnosis-card__error-text">{{ EMPTY_TEXTS.error }}</span>
        <el-button text size="small" @click="emit('retry')">重试</el-button>
      </div>

      <template v-else>
        <!-- 深链提示条（#3557）：从站内消息跳进来时筛选被 URL 改过，必须明写出来，
             否则「信号怎么变少了」会被当成数据问题。排在筛选条**上方**：
             它解释的是「下面这个筛选为什么不是全选」。 -->
        <div v-if="focusNote" class="diagnosis-card__focus" role="status">
          <span class="diagnosis-card__focus-text">{{ focusNote }}</span>
          <el-button text size="small" @click="emit('clear-focus')">{{
            FILTER_LABELS.showAll
          }}</el-button>
        </div>

        <!-- 筛选区只在「有持仓」时出现：没有标的可选的时候摆一个选择器是空控件。
             但「筛选后无匹配」必须保留它——否则用户没有任何入口把范围改回来。 -->
        <StrategyFilterBar
          v-if="hasHoldings"
          :strategies="strategies"
          :selected-codes="selectedCodes"
          :status="status"
          :disabled="loading"
          @change="onStrategyChange"
          @status-change="onStatusChange"
        />

        <!-- ③ 还没有持仓 -->
        <p v-if="!hasHoldings" class="diagnosis-card__hint">
          {{ EMPTY_TEXTS.noHolding }}
        </p>

        <!-- ④ 筛选后无匹配：**绝不能**复用上一态的文案 -->
        <div v-else-if="!filteredItems.length" class="diagnosis-card__empty">
          <p class="diagnosis-card__hint">{{ EMPTY_TEXTS.noMatch }}</p>
          <el-button text size="small" @click="emit('reset-filters')">{{
            FILTER_LABELS.reset
          }}</el-button>
        </div>

        <!-- ⑤ 列表：总览横条（全量口径）+ 逐标的信号 -->
        <template v-else>
          <p v-if="behaviorError" class="diagnosis-card__hint" role="status">
            {{ EMPTY_TEXTS.behaviorUnavailable }}
          </p>
          <BehaviorOverviewBar :summary="behavior?.summary ?? null" />
          <DiagnosisSignalList
            :items="filteredItems"
            :behavior="behavior"
            :strategies="strategies"
            :highlight-symbol="highlightSymbol"
          />
        </template>
      </template>
    </CardBlock>
  </div>
</template>

<script setup lang="ts">
/**
 * 策略诊断卡（#2224 / #2225 / #2225 P1）。
 *
 * 合规红线：后端 `contracts.py` 与 `allocation.py` 明确禁止「建议买入 / 建议卖出」措辞。
 * 本组件只做四件事——四态分派、把筛选事件转发给 composable、渲染总览条、渲染逐标的列表。
 * 一切中文都在 `diagnosisModel.ts`，本文件不写裸串（PRD 4.3）。
 *
 * `early_exit_cost` 可能为负（提前卖出反而躲过下跌），负数如实显示，
 * 绝不取绝对值或隐藏——那是用户行为里最有信息量的一半。
 */
import { computed } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type {
  BehaviorData,
  DiagnosisData,
  DiagnosisItem,
  EngineStrategyMeta
} from "@/api/strategyEngine";
import BehaviorOverviewBar from "./BehaviorOverviewBar.vue";
import DiagnosisSignalList from "./DiagnosisSignalList.vue";
import StrategyFilterBar from "./StrategyFilterBar.vue";
import {
  EMPTY_TEXTS,
  FILTER_LABELS,
  type StatusFilter
} from "./diagnosisModel";

defineOptions({ name: "StrategyDiagnosisCard" });

const props = withDefaults(
  defineProps<{
    diagnosis: DiagnosisData | null;
    behavior: BehaviorData | null;
    /** `GET /api/strategy/engine/strategies/` 的列表，用于把 code 翻成策略名 */
    strategies?: EngineStrategyMeta[];
    /** 筛选后的条目（由 composable 的 `visibleItems` 传入，含状态档过滤与清空勾选的短路） */
    visibleItems?: DiagnosisItem[];
    /** 当前勾选的策略 code；`null` = 全选 */
    selectedCodes?: string[] | null;
    /** 当前状态档 */
    status?: StatusFilter;
    loading?: boolean;
    error?: boolean;
    /** 行为画像单独失败：只降级横条，不进入整卡失败态 */
    behaviorError?: boolean;
    /** 深链提示文案（null = 不是从消息跳进来的，不渲染提示条） */
    focusNote?: string | null;
    /** 深链要定位的标的代码（null = 不定位），用于滚动与高亮 */
    highlightSymbol?: string | null;
  }>(),
  {
    strategies: () => [],
    selectedCodes: null,
    status: "all",
    loading: false,
    error: false,
    behaviorError: false,
    focusNote: null,
    highlightSymbol: null
  }
);

const emit = defineEmits<{
  (e: "retry"): void;
  (e: "strategy-change", codes: string[]): void;
  (e: "status-change", status: StatusFilter): void;
  (e: "reset-filters"): void;
  (e: "clear-focus"): void;
}>();

/** 转发筛选事件：组件只转达，要不要发请求由 composable 决定 */
function onStrategyChange(codes: string[]): void {
  emit("strategy-change", codes);
}

function onStatusChange(value: StatusFilter): void {
  emit("status-change", value);
}

/** 有持仓 = 后端真的回了 items（与「筛选后为空」是两件事） */
const hasHoldings = computed(() => (props.diagnosis?.items?.length ?? 0) > 0);

/**
 * 实际渲染的条目。
 * 没传 `visibleItems` 时退回全量：本组件可能在只有 `diagnosis` 的旧调用点复用，
 * 那时不该因为缺一个 prop 就把列表渲染成空。
 */
const filteredItems = computed<DiagnosisItem[]>(() =>
  props.visibleItems === undefined
    ? (props.diagnosis?.items ?? [])
    : props.visibleItems
);
</script>

<style lang="scss" scoped>
.diagnosis-card {
  display: flex;
  flex-direction: column;

  &__hint {
    margin: 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-tertiary-ink);
  }

  /* 深链提示条：与筛选区左对齐、同一行内给出「查看全部」出口 */
  &__focus {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
  }

  &__focus-text {
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-secondary);
  }

  &__empty {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
  }

  &__error {
    display: flex;
    gap: var(--space-2);
    align-items: center;
  }

  &__error-text {
    font-size: var(--text-label);
    color: var(--text-secondary);
  }
}
</style>
