<template>
  <ul class="diagnosis-card__list">
    <li
      v-for="row in rows"
      :key="row.symbol"
      :ref="el => registerRow(row.symbol, el)"
      class="diagnosis-card__item"
      :class="{ 'is-highlighted': row.symbol === highlightSymbol }"
      :tabindex="row.symbol === highlightSymbol ? -1 : undefined"
    >
      <div class="diagnosis-card__head">
        <span class="diagnosis-card__name">{{ row.title }}</span>
        <span class="diagnosis-card__symbol">{{ row.symbol }}</span>
        <!-- 样本不足要明示，而不是显示一串 0（#2224：数据不足 → WATCH 而非硬算） -->
        <span
          v-if="row.watching"
          class="diagnosis-card__pill diagnosis-card__pill--insufficient"
          >{{ FILTER_LABELS.insufficientPill }}</span
        >
      </div>

      <ul v-if="row.signals.length > 0" class="diagnosis-card__signals">
        <li
          v-for="signal in row.signals"
          :key="signal.strategy_code"
          class="diagnosis-card__signal"
        >
          <span class="diagnosis-card__strategy">{{ signal.strategy }}</span>
          <!-- 显示名 + 可点击展开的解释（PRD 4.3）：
               移动端没有 hover，统一用点击切换，不用长按（会触发系统文本选择） -->
          <MetricLabel
            :class="[
              'diagnosis-card__pill',
              `diagnosis-card__pill--${signal.action}`
            ]"
            :label="signal.display"
            :explain="signal.explain"
            :toggle-aria-label="`查看「${signal.display}」的口径说明`"
          />
          <!-- 「该状态自 X 日起」；无快照或当前是观望时整句不渲染（不猜、不编） -->
          <span v-if="signal.since" class="diagnosis-card__since">{{
            signal.since
          }}</span>
          <span class="diagnosis-card__reason">{{ signal.reason }}</span>
        </li>
      </ul>
      <p v-else class="diagnosis-card__insufficient">
        {{ FILTER_LABELS.insufficientRow }}
      </p>

      <!-- 行为反推：只陈述用户自己的历史事实（数值口径不随筛选变）。
           2026-12-10 重设计：点号连缀的长条改 4 列小网格，卖出时机用躲过/少赚双桶方向词 -->
      <div v-if="row.profile" class="diagnosis-card__behavior">
        <div class="diagnosis-card__cell">
          <MetricLabel
            :label="row.profile.classification"
            :explain="row.profile.classificationExplain"
            :toggle-aria-label="`查看「${row.profile.classification}」的归档口径`"
          />
          <span class="diagnosis-card__figure">{{
            row.profile.tradeCount
          }}</span>
        </div>
        <div class="diagnosis-card__cell">
          <MetricLabel
            :label="METRIC_LABELS.avg_hold_days"
            :explain="METRIC_EXPLAINS.avg_hold_days"
            toggle-aria-label="查看「平均拿了几天」的口径说明"
          />
          <span class="diagnosis-card__figure">{{
            row.profile.avgHoldDays
          }}</span>
        </div>
        <div class="diagnosis-card__cell">
          <MetricLabel
            :label="METRIC_LABELS.chase_buy_ratio"
            :explain="METRIC_EXPLAINS.chase_buy_ratio"
            toggle-aria-label="查看「追高买入的比例」的口径说明"
          />
          <span class="diagnosis-card__figure">{{
            row.profile.chaseBuyRatio
          }}</span>
        </div>
        <div class="diagnosis-card__cell">
          <MetricLabel
            :label="METRIC_LABELS.early_exit_cost"
            :explain="METRIC_EXPLAINS.early_exit_cost"
            toggle-aria-label="查看「卖出时机」的口径说明"
          />
          <span
            v-if="row.profile.earlyExitSides"
            class="diagnosis-card__figure"
            >{{ row.profile.earlyExitSides }}</span
          >
          <span v-else class="diagnosis-card__figure">{{
            EARLY_EXIT_LABELS.empty
          }}</span>
        </div>
      </div>
    </li>
  </ul>
</template>

<script setup lang="ts">
/**
 * 逐标的信号列表（#980 拆分自 `StrategyDiagnosisCard.vue`，本次再瘦身）。
 *
 * 职责只剩「渲染已经筛好的条目」：行为总览横条已移出到 `BehaviorOverviewBar`，
 * 本组件**不接收** `diagnosis`（避免有人顺手在这里再筛一遍）。
 *
 * 只渲染「后端说的事实」：策略名、区间显示名（人话）、reason（术语翻成人话）、
 * 状态起始日、样本量与行为画像。这里不构造任何倾向性措辞，
 * 也不对 null 值做 0 兜底（null = 数据不足，显示「—」）。
 *
 * 为什么先把条目摊平成 `rows` 再渲染：模板里反复 `profileOf(item.symbol)?.xxx`
 * 会逼出非空断言（`!`）或一堆 `??`，而行级视图模型让「哪个字段来自哪个口径」
 * 在脚本里一眼可见，模板只负责摆位置。
 */
import { computed } from "vue";
import type {
  BehaviorData,
  BehaviorProfile,
  DiagnosisItem,
  EngineStrategyMeta
} from "@/api/strategyEngine";
import MetricLabel from "./MetricLabel.vue";
import { useRowHighlight } from "./useRowHighlight";
import {
  EARLY_EXIT_LABELS,
  FILTER_LABELS,
  METRIC_EXPLAINS,
  METRIC_LABELS,
  actionDisplay,
  actionExplain,
  buildProfileMap,
  classifiedExplain,
  classifiedLabel,
  earlyExitSidesText,
  formatNullable,
  humanizeReason,
  stateSinceText,
  strategyName,
  tradeCountLabel
} from "./diagnosisModel";

defineOptions({ name: "DiagnosisSignalList" });

const props = withDefaults(
  defineProps<{
    /** 已按状态档过滤好的条目（空数组 = 本档无匹配，由父组件决定渲染哪种空态） */
    items?: DiagnosisItem[];
    behavior?: BehaviorData | null;
    /** `GET /api/strategy/engine/strategies/` 的列表，用于把 code 翻成策略名 */
    strategies?: EngineStrategyMeta[];
    /** 深链要定位的标的（#3557）：渲染高亮并把该行滚进视野 */
    highlightSymbol?: string | null;
  }>(),
  {
    items: () => [],
    behavior: null,
    strategies: () => [],
    highlightSymbol: null
  }
);

/** 深链定位（滚动 + 焦点）：DOM 副作用放进 composable，组件只交出 ref */
const { registerRow } = useRowHighlight(
  () => props.highlightSymbol,
  () => props.items
);

/** 单个信号行的展示字段（全部已翻译，模板不再调函数） */
interface SignalRow {
  strategy_code: string;
  action: string;
  strategy: string;
  display: string;
  explain: string;
  since: string;
  reason: string;
}

/** 行为画像行的展示字段 */
interface ProfileRow {
  classification: string;
  classificationExplain: string;
  tradeCount: string;
  avgHoldDays: string;
  chaseBuyRatio: string;
  /** 躲过/少赚双桶方向词；两侧皆空（无已配对卖出）为 null，模板显空态注记 */
  earlyExitSides: string | null;
}

interface ItemRow {
  symbol: string;
  title: string;
  /** 该标的是否处于「样本不够」状态（任一信号的 action 是 watch） */
  watching: boolean;
  signals: SignalRow[];
  profile: ProfileRow | null;
}

const profileMap = computed(() => buildProfileMap(props.behavior ?? null));

function toProfileRow(profile: BehaviorProfile): ProfileRow {
  return {
    classification: classifiedLabel(profile.classified_label),
    classificationExplain: classifiedExplain(profile.classified_label),
    tradeCount: tradeCountLabel(profile.trade_count),
    avgHoldDays: formatNullable(profile.avg_hold_days, "天"),
    chaseBuyRatio: formatNullable(profile.chase_buy_ratio, "%"),
    earlyExitSides: earlyExitSidesText(
      profile.early_exit_dodge_amount,
      profile.early_exit_dodge_count,
      profile.early_exit_gain_amount,
      profile.early_exit_gain_count
    )
  };
}

const rows = computed<ItemRow[]>(() =>
  props.items.map(item => {
    const profile = profileMap.value[item.symbol];
    return {
      symbol: item.symbol,
      title: item.name || item.symbol,
      watching: item.signals.some(signal => signal.action === "watch"),
      signals: item.signals.map(signal => ({
        strategy_code: signal.strategy_code,
        action: signal.action,
        strategy: strategyName(props.strategies, signal.strategy_code),
        display: actionDisplay(signal.action),
        explain: actionExplain(signal.action),
        since: stateSinceText(signal.state_since, signal.action),
        reason: humanizeReason(signal.reason)
      })),
      profile: profile ? toProfileRow(profile) : null
    };
  })
);
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

/* 逐标的事实块的次级文本：与总览横条共用同一套层级 */
.diagnosis-card__insufficient,
.diagnosis-card__behavior {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.diagnosis-card__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  max-height: 320px;
  padding: 0;
  margin: 0;
  overflow-y: auto;
  list-style: none;
}

.diagnosis-card__item {
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--border-light);

  &:last-child {
    padding-bottom: 0;
    border-bottom: none;
  }

  /* 深链定位行（#3557）：用 outline 而不是背景色——outline 不参与布局，
     高亮出现/消失不会让整列跳动；品牌色也避开了涨跌红绿的数据语义。 */
  &.is-highlighted {
    outline: 2px solid var(--brand-700);
    outline-offset: 2px;
    border-radius: var(--radius-sm);
  }
}

.diagnosis-card__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.diagnosis-card__name {
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
}

.diagnosis-card__symbol {
  font-family: var(--font-mono);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.diagnosis-card__signals {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: 0;
  margin: var(--space-2) 0 0;
  list-style: none;
}

.diagnosis-card__signal {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;

  /* 窄屏：策略名 / 状态胶囊 / reason 之间的间距收紧。
     媒体查询贴着被它覆盖的规则放（同特异性下源序即优先级） */
  @include bp.below("md") {
    gap: var(--space-1);
  }
}

.diagnosis-card__strategy {
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-secondary);
}

/* 状态起始日：只陈述快照事实，没有快照就整句不出现 */
.diagnosis-card__since {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 后端保证 reason 是客观陈述，这里只负责排版（不截断、不加前缀） */
.diagnosis-card__reason {
  flex: 1 1 100%;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.diagnosis-card__behavior {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-2);
  margin-top: var(--space-2);

  /* 窄屏：4 格折 2×2，与总览指标卡同节奏 */
  @include bp.below("md") {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.diagnosis-card__cell {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.diagnosis-card__figure {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

/* 状态胶囊：中性底色 + 文字级语义色，靠色相区分「落在哪个区间」
   ——刻意不用涨跌红绿，避免被读成盈亏。
   根元素由 `MetricLabel` 渲染（显示名 + ⓘ 展开按钮），这里只补胶囊外观。 */
.diagnosis-card__pill {
  padding: 0 var(--space-2);
  color: var(--text-secondary);
  background: var(--bg-muted);
  border-radius: var(--radius-pill);

  /* 显示名在子组件里，颜色由胶囊决定（区间色相） */
  :deep(.metric-label__name) {
    color: inherit;
  }

  &--buy {
    color: var(--color-info-ink);
    background: var(--color-primary-20);
  }

  &--hold {
    color: var(--text-secondary);
    background: var(--bg-muted);
  }

  &--reduce {
    color: var(--color-warning-ink);
    background: var(--color-warning-20);
  }

  &--sell {
    color: var(--color-danger-ink);
    background: var(--color-danger-20);
  }

  &--watch {
    color: var(--text-tertiary-ink);
    background: var(--bg-soft);
  }

  /* 样本不足：与「观望」区分开——前者是数据问题，后者是规则结论 */
  &--insufficient {
    padding: 0 var(--space-2);
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
    background: var(--bg-soft);
    border-radius: var(--radius-pill);
  }
}
</style>
