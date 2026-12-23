<!--
  基金体检 ③「持有成本账」段（#1941 四段 IA 修订）。

  回答「卖出付多少、每年付多少」：≥640px 赎回阶梯（左）+ A/C 平衡与年度成本（右），
  <640px 上下堆叠；7 天惩罚行用 --color-warning-10 底 + --color-warning-ink 字。
  缺数逐项「—」，长原因（后端 reason）挂在字段名旁的问号里——不铺正文。
-->
<template>
  <div class="fee-panel">
    <p v-if="!view.available" class="fee-panel__hint">
      {{ view.reason ?? "暂无费率数据" }}
    </p>
    <template v-else>
      <div class="fee-panel__grid">
        <section class="fee-panel__block">
          <header class="fee-panel__head">
            <h3 class="fee-panel__title">赎回费阶梯</h3>
            <BasisTip
              text="持有期区间含下界、不含上界（[0, 7) 读作「不足 7 天」）；持有越久费率越低。"
              aria-label="赎回费阶梯口径说明"
            />
          </header>
          <ul v-if="view.ladder.length" class="fee-panel__ladder">
            <li
              v-for="(row, index) in view.ladder"
              :key="index"
              class="fee-panel__ladder-row"
              :class="{ 'is-penalty': isPenalty(row) }"
            >
              <span class="fee-panel__ladder-cond">{{ row.condition }}</span>
              <span class="fee-panel__ladder-rate">{{ row.rate }}</span>
            </li>
          </ul>
          <p v-else class="fee-panel__hint">暂无赎回费档</p>
        </section>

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
                aria-label="A/C 平衡天数缺数原因"
              />
            </span>
            <span class="fee-panel__value">{{ view.acBalanceText }}</span>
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
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import {
  feeLedgerView,
  type FundDiagnosisSource,
  type RedeemLadderRow
} from "../diagnosisModel";

defineOptions({ name: "DiagnosisFeePanel" });

const props = defineProps<{ source: FundDiagnosisSource }>();

const ANNUAL_BASIS =
  "年度持有成本 = 管理费 + 托管费 + 销售服务费（年化，取费率页最近一次同步快照）；缺项保持「—」，不补 0。";

const view = computed(() => feeLedgerView(props.source));

/** 7 天惩罚档：与后端 short_term_redeem 同口径（条件文案来自同一条阶梯） */
function isPenalty(row: RedeemLadderRow): boolean {
  return (
    props.source.fee_ledger.short_term_redeem.available === true &&
    props.source.fee_ledger.short_term_redeem.applies === true &&
    row.condition === view.value.penaltyCondition
  );
}
</script>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.fee-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.fee-panel__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.fee-panel__grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3);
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

.fee-panel__ladder,
.fee-panel__annual {
  display: flex;
  flex-direction: column;
  padding: 0;
  margin: 0;
  list-style: none;
}

.fee-panel__ladder-row,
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

.fee-panel__ladder-row:first-child,
.fee-panel__annual-row:first-child {
  border-top: none;
}

/* 7 天惩罚档：暖黄底 + 警告文字级色，**与条件文案同行**（颜色不是唯一编码） */
.fee-panel__ladder-row.is-penalty {
  color: var(--color-warning-ink);
  background: var(--color-warning-10);
  border-radius: var(--radius-sm);
}

.fee-panel__ladder-cond,
.fee-panel__label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.fee-panel__label {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
}

.fee-panel__ladder-row.is-penalty .fee-panel__ladder-cond {
  font-weight: 600;
  color: var(--color-warning-ink);
}

.fee-panel__ladder-rate,
.fee-panel__value {
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.fee-panel__annual-row dd.fee-panel__value {
  margin: 0;
}

.fee-panel__row--total .fee-panel__value {
  font-weight: 600;
}

@include bp.above("sm") {
  .fee-panel__grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--space-compact);
  }
}
</style>
