<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type {
  ManagerConclusionBlock,
  ManagerConclusionRule
} from "@/api/products";
import { ruleCriterionTip, ruleMetricText } from "../deepModel";

/**
 * 结论带：三档跟踪强度 + 四条判据。
 *
 * ## 为什么要有这一块
 *
 * 四张图单独看是四个事实；没有收敛点，用户读完不知道自己该干什么。
 * 结论带把它们收成一句话——但**每句话都能回溯到下面的判据**，不是凭感觉给的评价。
 *
 * ## 词表：只说「跟踪强度」
 *
 * 「值得跟踪 / 观察 / 暂不跟踪」是**投入注意力的强度**，不是买卖动作。
 * 绝不出现「买入 / 卖出 / 加仓」——那既越过合规线，也越过了「不替用户下注」这条。
 *
 * ## 缺数据要显性
 *
 * `coverage_note` 写在最上面一行而不是折叠起来：只评估了 2 条就下「观察」，
 * 与评估了 4 条下「观察」不是同一句话。把它藏起来，等于用省略换取信心。
 */
const props = defineProps<{ block: ManagerConclusionBlock | null }>();

interface RuleCard {
  rule: ManagerConclusionRule;
  value: string;
  caption: string;
  tip: string;
  mark: string;
  tone: string;
}

function ruleMark(available: boolean, passed: boolean | null): string {
  if (!available) return "—";
  return passed ? "✓" : "✗";
}

function ruleTone(available: boolean, passed: boolean | null): string {
  if (!available) return "is-unknown";
  return passed ? "is-pass" : "is-fail";
}

const ruleCards = computed<RuleCard[]>(() =>
  (props.block?.rules ?? []).map(rule => {
    const metric = ruleMetricText(rule);
    return {
      rule,
      value: metric.value,
      caption: metric.caption,
      tip: ruleCriterionTip(rule),
      mark: ruleMark(rule.available, rule.passed),
      tone: ruleTone(rule.available, rule.passed)
    };
  })
);

/** 只在存在证据缺口时报覆盖率；4/4 全可评估时这句话是纯噪音 */
const hasDataGap = computed(() => {
  const b = props.block;
  if (!b) return false;
  return (
    (b.available_count ?? 0) < (b.total_count ?? 0) ||
    (b.coverage_note || "").includes("待数据接入")
  );
});

/**
 * 全满足时标题 + 四个 ✓ 已经把结论说完，不再用 `summary` 复读一遍；
 * 改成唯一没被展示的判据规则（满足条数下限），不满足/缺数据时才显示最紧约束。
 */
const headline = computed(() => {
  const b = props.block;
  if (!b) return "";
  const summary = b.summary || "";
  if (
    summary.includes("未满足") ||
    summary.includes("待数据接入") ||
    summary.includes("不足")
  ) {
    return summary;
  }
  const total = b.total_count ?? (b.rules?.length || 0);
  return `${b.satisfied ?? 0}/${total} 满足 · 低于 3 条降为「观察」`;
});
</script>

<template>
  <section
    v-if="block"
    class="dcon"
    :class="block.tier ? `tier-${block.tier}` : 'tier-none'"
  >
    <div class="dcon__head">
      <span class="dcon__label">{{ block.label || "暂不给结论" }}</span>
      <span v-if="hasDataGap" class="dcon__coverage">
        {{ block.coverage_note }}
      </span>
    </div>
    <p class="dcon__summary">{{ headline }}</p>
    <ul class="dcon__rules">
      <li
        v-for="card in ruleCards"
        :key="card.rule.key"
        class="dcon__rule"
        :class="card.tone"
      >
        <div class="dcon__rule-top">
          <span class="dcon__mark" :class="card.tone">{{ card.mark }}</span>
          <span class="dcon__rule-label">{{ card.rule.label }}</span>
          <BasisTip
            :text="card.tip"
            :aria-label="`${card.rule.label}判定说明`"
          />
        </div>
        <div class="dcon__rule-body">
          <span class="dcon__value">{{ card.value }}</span>
          <span class="dcon__caption">{{ card.caption }}</span>
        </div>
      </li>
    </ul>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";
@use "@/style/breakpoints" as bp;

.dcon {
  padding: var(--space-4);
  margin-top: var(--space-3);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-left-width: 3px;
  border-radius: var(--radius-md);
}

/* 档位只影响左边框轻重（强度阶梯）；品牌红与涨跌红同族，
   给正面档位「值得跟踪」上红边会被读成风险警戒，故一律走中性墨色阶梯 */
.dcon.tier-watch {
  border-left-color: var(--text-primary);
}

.dcon.tier-observe {
  border-left-color: var(--text-tertiary-ink);
}

.dcon.tier-skip,
.dcon.tier-none {
  border-left-color: var(--border-light);
}

.dcon__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  align-items: baseline;
}

.dcon__label {
  font-size: var(--text-heading);
  font-weight: 600;
  color: var(--text-primary);
}

.dcon__coverage {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dcon__summary {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.dcon__rules {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
  padding: 0;
  margin: var(--space-3) 0 0;
  list-style: none;
}

.dcon__rule {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dcon__rule-top {
  display: flex;
  gap: var(--space-1);
  align-items: center;
}

.dcon__mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  font-size: var(--text-small);
  border-radius: 50%;
}

.dcon__mark.is-pass {
  color: var(--color-rise-ink);
  background: var(--brand-100);
}

.dcon__mark.is-fail {
  color: var(--color-fall-ink);
  background: var(--brand-100);
}

.dcon__mark.is-unknown {
  color: var(--text-tertiary-ink);
  background: var(--bg-soft);
}

.dcon__rule-label {
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dcon__rule-body {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.dcon__value {
  font-size: var(--text-heading);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
  color: var(--text-primary);
}

.dcon__rule.is-unknown .dcon__value {
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-tertiary-ink);
}

.dcon__caption {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

@include bp.below("sm") {
  .dcon__rules {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
