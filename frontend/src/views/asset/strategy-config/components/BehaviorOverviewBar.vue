<template>
  <!--
    行为反推总览：一条浅底横条，先给一句「你实际在怎么做」，再看逐标的细节。

    **恒为全量口径**：数据源永远是 `behavior.summary`，不接收 `visibleItems`，
    从结构上杜绝「随筛选重算」（PRD 6.5）——这些指标与策略无关，若随勾选上下跳，
    用户无法解释它为什么变了。末尾固定加注「（全量口径）」。
  -->
  <div v-if="summary && summary.symbol_count > 0" class="overview-bar">
    <MetricLabel
      :label="METRIC_LABELS.dominant_style"
      :explain="METRIC_EXPLAINS.dominant_style"
      toggle-aria-label="查看「你实际在怎么做」的口径说明"
    />
    <span class="overview-bar__value">{{
      classifiedLabel(summary.dominant_label)
    }}</span>
    <span class="overview-bar__meta">
      <MetricLabel
        :label="METRIC_LABELS.avg_hold_days"
        :explain="METRIC_EXPLAINS.avg_hold_days"
        toggle-aria-label="查看「平均拿了几天」的口径说明"
      />
      <span class="overview-bar__figure">{{
        formatNullable(summary.avg_hold_days, "天")
      }}</span>
      <span class="overview-bar__dot" aria-hidden="true">·</span>
      <MetricLabel
        :label="METRIC_LABELS.chase_buy_ratio"
        :explain="METRIC_EXPLAINS.chase_buy_ratio"
        toggle-aria-label="查看「追高买入的比例」的口径说明"
      />
      <span class="overview-bar__figure">{{
        formatNullable(summary.avg_chase_buy_ratio, "%")
      }}</span>
      <span class="overview-bar__dot" aria-hidden="true">·</span>
      <MetricLabel
        :label="METRIC_LABELS.early_exit_cost"
        :explain="METRIC_EXPLAINS.early_exit_cost"
        toggle-aria-label="查看「早卖的得失」的口径说明"
      />
      <span class="overview-bar__figure">{{
        formatSignedMoney(summary.total_early_exit_cost)
      }}</span>
      <span class="overview-bar__dot" aria-hidden="true">·</span>
      <MetricLabel
        :label="METRIC_LABELS.actual_vs_hold"
        :explain="METRIC_EXPLAINS.actual_vs_hold"
        toggle-aria-label="查看「拿住不动差多少」的口径说明"
      />
      <span class="overview-bar__figure">{{
        formatSignedPct(summary.actual_vs_hold?.diff_pct)
      }}</span>
      <span class="overview-bar__scope">{{ FILTER_LABELS.overviewScope }}</span>
    </span>
  </div>
</template>

<script setup lang="ts">
/**
 * 行为画像总览横条（从 `DiagnosisSignalList` 移出）。
 *
 * 四项指标 + 一句口径注记。数值口径不变：`diff_pct` 与 `early_exit_cost`
 * **允许为负**（负=躲过下跌 / 跑输一直拿着），负数如实显示，绝不取绝对值。
 *
 * 后端 `actual_vs_hold` 是**对照对象**，`diff_pct` 才是「拿住不动差多少」。
 * 把整个对象传给 formatSignedPct 会在 round() 里抛 `toFixed is not a function`，
 * Vue 只 warn 不恢复，整张诊断卡停渲染——2026-12-07 真机复现过，勿改回。
 */
import type { BehaviorData } from "@/api/strategyEngine";
import MetricLabel from "./MetricLabel.vue";
import {
  FILTER_LABELS,
  METRIC_EXPLAINS,
  METRIC_LABELS,
  classifiedLabel,
  formatNullable,
  formatSignedMoney,
  formatSignedPct
} from "./diagnosisModel";

defineOptions({ name: "BehaviorOverviewBar" });

withDefaults(
  defineProps<{
    /** 恒传 `behavior.summary`（全量口径）；不接收筛选结果 */
    summary?: BehaviorData["summary"] | null;
  }>(),
  { summary: null }
);
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.overview-bar {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
  padding: var(--space-2) var(--space-3);
  margin-bottom: var(--space-3);
  background: var(--bg-soft);
  border-radius: var(--radius-sm);

  /* 窄屏：逐标的事实块改竖排，解释展开后不再折行挤压 */
  @include bp.below("md") {
    flex-direction: column;
    gap: var(--space-1);
  }
}

.overview-bar__value {
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.overview-bar__meta {
  display: flex;
  flex: 1 1 100%;
  flex-wrap: wrap;
  gap: var(--space-1);
  align-items: baseline;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.overview-bar__figure {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.overview-bar__dot {
  color: var(--border-default);
}

.overview-bar__scope {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
