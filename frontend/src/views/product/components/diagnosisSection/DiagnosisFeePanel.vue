<!--
  基金体检 ③「持有成本账」段（#1941 四段 IA 修订；2026-12-25 去重）。

  回答「卖出要付多少、每年付多少」——只给**替你算出来的数**：

  - 7 天惩罚：持有不足 7 天会被额外收费（有则一行警示，无则整行不出现）；
  - A/C 平衡天数 / 年度持有成本（管理费 + 托管费 + 销售服务费）。

  ## 为什么这里不再画赎回费阶梯（2026-12-25 去重）

  阶梯是**资料**，不是**诊断**，且「基金资料 · 费率」里已经有同源同值的完整阶梯
  （`ProductFundSection` 的 `FundFeeGuide`，读的是同一张 `fee_ratios`）。
  同一份数据两个入口既违反 design.md「一个数据只有一个可用入口」，也让人以为
  体检在重复罗列；把它留在这里，这个面板怎么排都像复制粘贴。

  保留在基金资料那一侧还有一个硬理由：那块是**免费可见**的，体检在 Pro 付费墙内。
  删免费区 = 把费率事实锁进付费墙。
-->
<template>
  <div class="fee-panel">
    <p v-if="!view.available" class="fee-panel__hint">
      {{ view.reason ?? "暂无费率数据" }}
    </p>
    <template v-else>
      <p v-if="view.penaltyText" class="fee-panel__penalty">
        持有不足 {{ PENALTY_DAYS }} 天，赎回费
        <strong class="fee-panel__penalty-rate">{{ view.penaltyText }}</strong>
        ——这条最容易踩，短期进出等于白付一次。
      </p>

      <section class="fee-panel__block">
        <header class="fee-panel__head">
          <h3 class="fee-panel__title">持有成本</h3>
          <BasisTip :text="ANNUAL_BASIS" aria-label="年度持有成本口径说明" />
        </header>

        <div class="fee-panel__row">
          <span class="fee-panel__label">
            A/C 平衡天数
            <BasisTip
              v-if="view.acBalanceReason"
              :text="view.acBalanceReason"
              aria-label="A/C 平衡天数口径说明"
            />
          </span>
          <span
            class="fee-panel__value"
            :class="{ 'is-muted': !view.acBalanceApplicable }"
            >{{ view.acBalanceText }}</span
          >
        </div>

        <dl class="fee-panel__annual">
          <div
            v-for="row in view.annualRows"
            :key="row.key"
            class="fee-panel__annual-row"
          >
            <dt class="fee-panel__label">{{ row.label }}</dt>
            <dd class="fee-panel__value">{{ row.value }}</dd>
          </div>
        </dl>
        <div class="fee-panel__row fee-panel__row--total">
          <span class="fee-panel__label">
            年度持有成本
            <BasisTip
              v-if="view.annualReason"
              :text="view.annualReason"
              aria-label="年度持有成本缺数原因"
            />
          </span>
          <span class="fee-panel__value">{{ view.annualTotalText }}</span>
        </div>
      </section>

      <p class="fee-panel__pointer">
        完整赎回费阶梯见「基金资料 · 费率」，与这里同源同值。
      </p>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import { feeLedgerView, type FundDiagnosisSource } from "../diagnosisModel";

defineOptions({ name: "DiagnosisFeePanel" });

const props = defineProps<{ source: FundDiagnosisSource }>();

/** 惩罚档阈值（后端 `short_term_redeem.threshold_days`，与阶梯文案同源） */
const PENALTY_DAYS =
  props.source.fee_ledger.short_term_redeem.threshold_days ?? 7;

const ANNUAL_BASIS =
  "年度持有成本 = 管理费 + 托管费 + 销售服务费（年化，取费率页最近一次同步快照）；缺项保持「—」，不补 0。";

const view = computed(() => feeLedgerView(props.source));
</script>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.fee-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.fee-panel__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 7 天惩罚：一行警示，不用红底铺满（它是概率性代价，不是故障） */
.fee-panel__penalty {
  padding: var(--space-2) var(--space-3);
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--color-warning-ink);
  background: var(--color-warning-10);
  border: 1px solid var(--color-warning-30);
  border-radius: var(--radius-sm);
}

.fee-panel__penalty-rate {
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.fee-panel__block {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;
}

.fee-panel__head {
  display: flex;
  gap: var(--space-1);
  align-items: baseline;
}

.fee-panel__title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-secondary);
}

.fee-panel__annual {
  display: flex;
  flex-direction: column;
  padding: 0;
  margin: 0;
  list-style: none;
}

.fee-panel__annual-row,
.fee-panel__row {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
  min-height: 36px;
  padding: 0 var(--space-2);
  border-top: 1px solid var(--border-subtle);
}

.fee-panel__annual-row:first-child {
  border-top: none;
}

.fee-panel__label {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.fee-panel__value {
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

/* 「不适用」是结论不是数值，压到辅助色，避免和金额抢同一视觉层级 */
.fee-panel__value.is-muted {
  color: var(--text-tertiary-ink);
}

.fee-panel__annual-row dd.fee-panel__value {
  margin: 0;
}

.fee-panel__row--total .fee-panel__value {
  font-weight: 600;
}

/* 指向免费区的费率卡：说清楚「去哪儿看」，但不做假链接（本页锚点由页内导航负责） */
.fee-panel__pointer {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

@include bp.above("sm") {
  .fee-panel__annual-row,
  .fee-panel__row {
    padding: 0 var(--space-3);
  }
}
</style>
