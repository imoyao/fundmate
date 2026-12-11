<template>
  <!--
    行为反推总览：指标卡网格（2026-12-10 重设计，设计文档 §3.4）。

    **恒为全量口径**：数据源永远是 `behavior.summary`，不接收 `visibleItems`，
    从结构上杜绝「随筛选重算」（PRD 6.5）——这些指标与策略无关，若随勾选上下跳，
    用户无法解释它为什么变了。末尾固定加注「（全量口径）」。

    布局判据（符合人类使用直觉）：上排 4 张等宽小卡「标签上、数值下」，窄屏折 2×2，
    互不挤压；「卖出时机」通栏卡按躲过/少赚两侧展示，**恒正金额 + 方向词**，
    页面上不再出现带符号负数金额。
  -->
  <div v-if="summary && summary.symbol_count > 0" class="overview-bar">
    <div class="overview-bar__grid">
      <div class="overview-card">
        <MetricLabel
          :label="METRIC_LABELS.dominant_style"
          :explain="METRIC_EXPLAINS.dominant_style"
          toggle-aria-label="查看「你实际在怎么做」的口径说明"
        />
        <span class="overview-card__value">{{
          classifiedLabel(summary.dominant_label)
        }}</span>
      </div>
      <div class="overview-card">
        <MetricLabel
          :label="METRIC_LABELS.avg_hold_days"
          :explain="METRIC_EXPLAINS.avg_hold_days"
          toggle-aria-label="查看「平均拿了几天」的口径说明"
        />
        <span class="overview-card__value">{{
          formatNullable(summary.avg_hold_days, "天")
        }}</span>
      </div>
      <div class="overview-card">
        <MetricLabel
          :label="METRIC_LABELS.chase_buy_ratio"
          :explain="METRIC_EXPLAINS.chase_buy_ratio"
          toggle-aria-label="查看「追高买入的比例」的口径说明"
        />
        <span class="overview-card__value">{{
          formatNullable(summary.avg_chase_buy_ratio, "%")
        }}</span>
      </div>
      <div class="overview-card">
        <MetricLabel
          :label="METRIC_LABELS.actual_vs_hold"
          :explain="METRIC_EXPLAINS.actual_vs_hold"
          toggle-aria-label="查看「拿住不动差多少」的口径说明"
        />
        <span class="overview-card__value">{{
          formatSignedPct(summary.actual_vs_hold?.diff_pct)
        }}</span>
      </div>
    </div>

    <div class="overview-card overview-card--wide">
      <div class="overview-card__head">
        <MetricLabel
          :label="METRIC_LABELS.early_exit_cost"
          :explain="METRIC_EXPLAINS.early_exit_cost"
          :explain-note="basisNote"
          toggle-aria-label="查看「卖出时机」的口径说明"
        />
        <span v-if="pairsTotalText" class="overview-card__meta">{{
          pairsTotalText
        }}</span>
      </div>
      <p v-if="sidesText" class="overview-card__sides">{{ sidesText }}</p>
      <p v-else class="overview-card__empty">{{ EARLY_EXIT_LABELS.empty }}</p>
      <p v-if="netText || basisNote" class="overview-card__note">
        <template v-if="netText"
          >{{ EARLY_EXIT_LABELS.netPrefix }}：{{ netText }}</template
        >
        <template v-if="netText && basisNote"> · </template>
        <template v-if="basisNote">{{ basisNote }}</template>
        <span class="overview-bar__scope">{{
          FILTER_LABELS.overviewScope
        }}</span>
      </p>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 行为画像总览指标卡（2026-12-10 重设计，从单行横条改网格）。
 *
 * 口径不变的两条铁律：
 * - `diff_pct` 与 `early_exit_cost` **允许为负**（负=躲过下跌 / 跑输一直拿着），
 *   后端契约字段原样保留；但**展示层**的卖出时机改用躲过/少赚双桶恒正数 +
 *   方向词（`earlyExitSidesText` / `earlyExitNetText`），带符号值不再上屏。
 * - 后端 `actual_vs_hold` 是**对照对象**，`diff_pct` 才是「拿住不动差多少」。
 *   把整个对象传给 formatSignedPct 会在 round() 里抛 `toFixed is not a function`，
 *   Vue 只 warn 不恢复，整张诊断卡停渲染——2026-12-07 真机复现过，勿改回。
 */
import { computed } from "vue";
import type { BehaviorData } from "@/api/strategyEngine";
import MetricLabel from "./MetricLabel.vue";
import {
  EARLY_EXIT_LABELS,
  FILTER_LABELS,
  METRIC_EXPLAINS,
  METRIC_LABELS,
  classifiedLabel,
  earlyExitNetText,
  earlyExitSidesText,
  formatNullable,
  formatSignedPct
} from "./diagnosisModel";

defineOptions({ name: "BehaviorOverviewBar" });

const props = withDefaults(
  defineProps<{
    /** 恒传 `behavior.summary`（全量口径）；不接收筛选结果 */
    summary?: BehaviorData["summary"] | null;
  }>(),
  { summary: null }
);

/** 躲过/少赚双桶合并行；split 为 null 或两侧皆 0 ⇒ null（显「—」+ 空态注记） */
const sidesText = computed(() =>
  earlyExitSidesText(
    props.summary?.early_exit_split?.dodge_amount,
    props.summary?.early_exit_split?.dodge_count,
    props.summary?.early_exit_split?.gain_amount,
    props.summary?.early_exit_split?.gain_count
  )
);

/** 净效果（带符号入参）：gain − dodge，方向在词里（整体少赚 / 整体少亏 / 整体持平） */
const netText = computed(() => {
  const split = props.summary?.early_exit_split;
  if (!split) return null;
  return earlyExitNetText(split.gain_amount - split.dodge_amount);
});

/** 基准日显性化：「从什么时候不卖」的答案就是它 */
const basisNote = computed(() => {
  const day = props.summary?.early_exit_split?.window_end;
  return day ? EARLY_EXIT_LABELS.basisNote(day) : "";
});

const pairsTotalText = computed(() => {
  const split = props.summary?.early_exit_split;
  if (!split) return "";
  return EARLY_EXIT_LABELS.pairsTotal(split.dodge_count + split.gain_count);
});
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.overview-bar {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  margin-bottom: var(--space-3);
  background: var(--bg-soft);
  border-radius: var(--radius-sm);
}

.overview-bar__grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-2);

  /* 窄屏：4 卡折 2×2，标签与数值保持上下结构不被挤压 */
  @include bp.below("md") {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.overview-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-2) var(--space-3);
  background: var(--bg-muted);
  border-radius: var(--radius-sm);

  &--wide {
    gap: var(--space-1);
  }
}

.overview-card__value {
  font-size: var(--text-num-strong);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.overview-card__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
}

.overview-card__meta {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.overview-card__sides {
  margin: 0;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.overview-card__empty {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.overview-card__note {
  margin: 0;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.overview-bar__scope {
  margin-left: var(--space-1);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
