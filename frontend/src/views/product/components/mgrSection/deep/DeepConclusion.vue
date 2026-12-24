<script setup lang="ts">
import type { ManagerConclusionBlock } from "@/api/products";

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
defineProps<{ block: ManagerConclusionBlock | null }>();

function ruleMark(available: boolean, passed: boolean | null): string {
  if (!available) return "—";
  return passed ? "✓" : "✗";
}

function ruleClass(available: boolean, passed: boolean | null): string {
  if (!available) return "is-unknown";
  return passed ? "is-pass" : "is-fail";
}
</script>

<template>
  <section
    v-if="block"
    class="dcon"
    :class="block.tier ? `tier-${block.tier}` : 'tier-none'"
  >
    <div class="dcon__head">
      <span class="dcon__label">{{ block.label || "暂不给结论" }}</span>
      <span class="dcon__coverage">{{ block.coverage_note }}</span>
    </div>
    <p class="dcon__summary">{{ block.summary }}</p>
    <ul class="dcon__rules">
      <li v-for="rule in block.rules" :key="rule.key" class="dcon__rule">
        <span
          class="dcon__mark"
          :class="ruleClass(rule.available, rule.passed)"
        >
          {{ ruleMark(rule.available, rule.passed) }}
        </span>
        <span class="dcon__rule-label">{{ rule.label }}</span>
        <span class="dcon__rule-observed">
          {{ rule.available ? rule.observed || rule.criterion : rule.reason }}
        </span>
      </li>
    </ul>
    <p class="dcon__note">
      档位是**跟踪强度**（值不值得花时间盯），不是买卖建议。判据阈值与实测值见下。
    </p>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.dcon {
  padding: var(--space-4);
  margin-top: var(--space-3);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-left-width: 3px;
  border-radius: var(--radius-md);
}

/* 档位只影响左边框轻重（强度阶梯），不用红绿——红绿是涨跌语义专用 */
.dcon.tier-watch {
  border-left-color: var(--brand-700, var(--brand-ink));
}

.dcon.tier-observe {
  border-left-color: var(--brand-ink);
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
  font-size: var(--text-label);
  color: var(--text-primary);
}

.dcon__coverage {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dcon__summary {
  margin: var(--space-2) 0 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dcon__rules {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: 0;
  margin: var(--space-2) 0 0;
  list-style: none;
}

.dcon__rule {
  display: grid;
  grid-template-columns: 16px 96px minmax(0, 1fr);
  gap: var(--space-2);
  font-size: var(--text-small);
}

.dcon__mark {
  text-align: center;
}

.dcon__mark.is-pass {
  color: var(--color-rise-ink);
}

.dcon__mark.is-fail {
  color: var(--color-fall-ink);
}

.dcon__mark.is-unknown {
  color: var(--text-tertiary-ink);
}

.dcon__rule-label {
  color: var(--text-secondary);
}

.dcon__rule-observed {
  color: var(--text-tertiary-ink);
}

.dcon__note {
  margin: var(--space-2) 0 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}
</style>
