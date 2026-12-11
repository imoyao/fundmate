<template>
  <!-- 行为反推：只陈述用户自己的历史事实（数值口径不随筛选变）。
       2026-12-10 重设计：点号连缀的长条改 4 列小网格，卖出时机用躲过/少赚双桶方向词。
       2026-12-11（#980 门禁回红修复）：整块拆出自 `DiagnosisSignalList.vue`，
       该文件因本次新增已超 400 行阈值。 -->
  <div v-if="row" class="diagnosis-card__behavior">
    <div class="diagnosis-card__cell">
      <MetricLabel
        :label="row.classification"
        :explain="row.classificationExplain"
        :toggle-aria-label="`查看「${row.classification}」的归档口径`"
      />
      <span class="diagnosis-card__figure">{{ row.tradeCount }}</span>
    </div>
    <div class="diagnosis-card__cell">
      <MetricLabel
        :label="METRIC_LABELS.avg_hold_days"
        :explain="METRIC_EXPLAINS.avg_hold_days"
        toggle-aria-label="查看「平均拿了几天」的口径说明"
      />
      <span class="diagnosis-card__figure">{{ row.avgHoldDays }}</span>
    </div>
    <div class="diagnosis-card__cell">
      <MetricLabel
        :label="METRIC_LABELS.chase_buy_ratio"
        :explain="METRIC_EXPLAINS.chase_buy_ratio"
        toggle-aria-label="查看「追高买入的比例」的口径说明"
      />
      <span class="diagnosis-card__figure">{{ row.chaseBuyRatio }}</span>
    </div>
    <div class="diagnosis-card__cell">
      <MetricLabel
        :label="METRIC_LABELS.early_exit_cost"
        :explain="METRIC_EXPLAINS.early_exit_cost"
        toggle-aria-label="查看「卖出时机」的口径说明"
      />
      <span v-if="row.earlyExitSides" class="diagnosis-card__figure">{{
        row.earlyExitSides
      }}</span>
      <span v-else class="diagnosis-card__figure">{{
        EARLY_EXIT_LABELS.empty
      }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 行为画像 4 格小网格（拆分自 `DiagnosisSignalList.vue`，#980 门禁）。
 *
 * 职责只剩「把一行 BehaviorProfile 翻译成人话并排版」：分类档位（含归档口径
 * 解释）、平均持有天数、追高买入比例、卖出时机（躲过/少赚双桶方向词）。
 * 这里不构造任何倾向性措辞，也不对 null 值做 0 兜底（null = 数据不足，显示「—」）。
 */
import { computed } from "vue";
import type { BehaviorProfile } from "@/api/strategyEngine";
import MetricLabel from "./MetricLabel.vue";
import {
  EARLY_EXIT_LABELS,
  METRIC_EXPLAINS,
  METRIC_LABELS,
  classifiedExplain,
  classifiedLabel,
  earlyExitSidesText,
  formatNullable,
  tradeCountLabel
} from "./diagnosisModel";

defineOptions({ name: "DiagnosisBehaviorCells" });

const props = defineProps<{
  /** 该标的的行为画像；null（无画像数据）时整块不渲染 */
  profile: BehaviorProfile | null;
}>();

/** 行为画像行的展示字段（全部已翻译，模板不再调函数） */
interface ProfileRow {
  classification: string;
  classificationExplain: string;
  tradeCount: string;
  avgHoldDays: string;
  chaseBuyRatio: string;
  /** 躲过/少赚双桶方向词；两侧皆空（无已配对卖出）为 null，模板显空态注记 */
  earlyExitSides: string | null;
}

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

const row = computed<ProfileRow | null>(() =>
  props.profile ? toProfileRow(props.profile) : null
);
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

/* 行为画像：与逐标的事实块的次级文本共用同一套层级 */
.diagnosis-card__behavior {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-2);
  margin: 0;
  margin-top: var(--space-2);
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);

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
</style>
