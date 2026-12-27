<script setup lang="ts">
import BasisTip from "@/components/BasisTip/index.vue";

/**
 * 「交易确认日」时间线（#1968 补缺）。
 *
 * 基金申赎不是实时成交：截点以交易日 15:00 划分，确认与可赎各顺延一个交易日。
 * 这段是交易规则知识，不属于任何后端字段，和 `FundFeeGuide` 同级放在基金资料卡内。
 */
const STEPS = [
  {
    key: "submit",
    time: "T 日 15:00 前",
    title: "提交申请",
    desc: "按当日净值计算"
  },
  {
    key: "confirm",
    time: "T+1 日",
    title: "确认份额",
    desc: "可查看持仓"
  },
  {
    key: "redeem",
    time: "T+2 日起",
    title: "可发起赎回",
    desc: "具体以基金合同为准"
  }
] as const;

const TIMELINE_TIP =
  "交易日 15:00 前提交按当日净值，15:00 后或非交易日顺延至下一交易日；确认与可赎时间以基金合同及销售机构为准。";
</script>

<template>
  <div class="trade-timeline">
    <div class="trade-timeline__head">
      <span class="trade-timeline__title">交易确认日</span>
      <BasisTip :text="TIMELINE_TIP" aria-label="交易确认日口径说明" />
    </div>
    <ol class="trade-timeline__steps">
      <li
        v-for="(step, index) in STEPS"
        :key="step.key"
        class="trade-timeline__step"
      >
        <div class="trade-timeline__marker">{{ index + 1 }}</div>
        <div class="trade-timeline__content">
          <p class="trade-timeline__time">{{ step.time }}</p>
          <p class="trade-timeline__name">{{ step.title }}</p>
          <p class="trade-timeline__desc">{{ step.desc }}</p>
        </div>
      </li>
    </ol>
  </div>
</template>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.trade-timeline {
  padding-top: var(--space-3);
  border-top: 1px solid var(--border-light);
}

.trade-timeline__head {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-2);
}

.trade-timeline__title {
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-secondary);
}

.trade-timeline__steps {
  display: flex;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}

.trade-timeline__step {
  position: relative;
  display: flex;
  flex: 1;
  gap: var(--space-2);
  align-items: flex-start;
  min-width: 0;
  padding: var(--space-2);
  background: var(--bg-subtle);
  border-radius: var(--radius-sm);
}

/* 步骤之间的箭头连接线：纯装饰，不承载信息 */
.trade-timeline__step + .trade-timeline__step::before {
  position: absolute;
  top: 50%;
  left: calc(var(--space-2) * -1);
  font-size: var(--text-label);
  line-height: 1;
  color: var(--text-tertiary);
  content: "→";
  transform: translate(-50%, -50%);
}

.trade-timeline__marker {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  font-size: var(--text-label);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1;
  color: var(--brand-ink);
  background: var(--brand-100);
  border-radius: var(--radius-pill);
}

.trade-timeline__content {
  min-width: 0;
}

.trade-timeline__time {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.trade-timeline__name,
.trade-timeline__desc {
  margin: 2px 0 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
}

.trade-timeline__desc {
  color: var(--text-tertiary-ink);
}

@include bp.below("sm") {
  .trade-timeline__steps {
    flex-direction: column;
  }

  .trade-timeline__step + .trade-timeline__step::before {
    top: calc(var(--space-2) * -1);
    left: 50%;
    content: "↓";
    transform: translate(-50%, -50%);
  }
}
</style>
