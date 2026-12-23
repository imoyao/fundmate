<!--
  组合同源集中的两块事实（#1943 P1）：权重集中度 + 穿透股票仓位。

  从 `SourceConcentrationPanel.vue` 拆出（`check_vue_size` 400 行闸门）：两块同属
  「组合表面分散度」的量化，与经理/管理人同源集中不共用任何分组逻辑，拆出后父面板
  只保留三段之间的排版。

  口径纪律：两块都只出事实与阈值档位，**不给目标区间、不给买卖建议**；
  缺数一律「—」，`available=false` 显示后端 `reason`，不补 0。
-->
<template>
  <section class="metrics-block">
    <div class="metrics-block__group">
      <h3 class="metrics-block__title">权重集中度</h3>
      <p v-if="!weight?.available" class="metrics-block__hint">
        {{ weight?.reason ?? "暂无权重集中度数据" }}
      </p>
      <template v-else>
        <dl class="metrics-block__stats">
          <div class="metrics-block__stat">
            <dt class="metrics-block__stat-label">有效基金数</dt>
            <dd class="metrics-block__stat-value">
              {{ fmtNum(weight.effective_fund_count, 1) }}
            </dd>
          </div>
          <div class="metrics-block__stat">
            <dt class="metrics-block__stat-label">HHI</dt>
            <dd class="metrics-block__stat-value">
              {{ fmtNum(weight.hhi, 4) }}
            </dd>
          </div>
          <div class="metrics-block__stat">
            <dt class="metrics-block__stat-label">第一大占比</dt>
            <dd
              class="metrics-block__stat-value"
              :class="`is-${weight.level ?? 'info'}`"
            >
              {{ fmtPct(weight.top1_pct) }}
              <span v-if="weight.level_label" class="metrics-block__stat-tag">
                {{ weight.level_label }}
              </span>
            </dd>
          </div>
          <div class="metrics-block__stat">
            <dt class="metrics-block__stat-label">前三大合计</dt>
            <dd class="metrics-block__stat-value">
              {{ fmtPct(weight.top3_pct) }}
            </dd>
          </div>
        </dl>
        <p v-if="weight.thresholds" class="metrics-block__meta">
          第一大占比 留意 ≥{{ weight.thresholds.watch_pct }}% / 偏高 ≥{{
            weight.thresholds.caution_pct
          }}%
        </p>
      </template>
    </div>

    <div class="metrics-block__group">
      <h3 class="metrics-block__title">穿透股票仓位</h3>
      <p v-if="!equity?.available" class="metrics-block__hint">
        {{ equity?.reason ?? "暂无股票仓位数据" }}
      </p>
      <template v-else>
        <div class="metrics-block__row">
          <span class="metrics-block__name">组合加权股票仓位</span>
          <span class="metrics-block__value">{{
            fmtPct(equity.equity_pct)
          }}</span>
        </div>
        <p class="metrics-block__meta">
          覆盖持仓市值 {{ fmtPct(equity.coverage_pct) }}
          <template v-if="equity.missing_count">
            · {{ equity.missing_count }} 只基金未披露仓位（不归一化到 100%）
          </template>
        </p>
        <p v-if="equity.risk_band" class="metrics-block__meta">
          <span
            class="metrics-block__band-tag"
            :class="`is-${equity.risk_band.level}`"
          >
            {{ equity.risk_band.level_label || "未设风险偏好" }}
          </span>
          <template v-if="equity.risk_band.band_text">
            · {{ equity.risk_band.band_text }}
          </template>
          <template v-if="equity.risk_band.deviation_pp">
            · 偏离 {{ equity.risk_band.deviation_pp.toFixed(2) }} 个百分点
          </template>
          <template v-if="equity.risk_band.profile_label">
            · 风险偏好 {{ equity.risk_band.profile_label }}
          </template>
        </p>
        <ul v-if="equity.missing?.length" class="metrics-block__missing">
          <li
            v-for="item in equity.missing"
            :key="item.fund_code"
            class="metrics-block__row"
          >
            <span class="metrics-block__name">{{
              item.fund_name ?? item.fund_code
            }}</span>
            <span class="metrics-block__meta">{{
              fmtPct(item.weight_pct)
            }}</span>
          </li>
        </ul>
      </template>
    </div>
  </section>
</template>

<script setup lang="ts">
import type {
  FundWeightConcentrationBlock,
  PortfolioEquityExposureBlock
} from "@/api/holdingOverlap";

defineOptions({ name: "SourceConcentrationMetrics" });

defineProps<{
  weight: FundWeightConcentrationBlock | null;
  equity: PortfolioEquityExposureBlock | null;
}>();

/** 2 位百分比：值已是百分数（不是 0~1 小数），缺数统一「—」 */
const fmtPct = (value: number | null | undefined): string =>
  value == null ? "—" : `${value.toFixed(2)}%`;

/** 数值格式化：`digits` 位小数，缺数一律「—」不补 0 */
const fmtNum = (value: number | null | undefined, digits: number): string =>
  value == null ? "—" : value.toFixed(digits);
</script>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.metrics-block {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.metrics-block__group {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-2) 0;
  border-top: 1px solid var(--border-default);
}

.metrics-block__title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-secondary);
}

.metrics-block__hint,
.metrics-block__meta {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.metrics-block__stats {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3) var(--space-compact);
  margin: 0;
}

.metrics-block__stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.metrics-block__stat-label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.metrics-block__stat-value {
  display: flex;
  gap: var(--space-1);
  align-items: baseline;
  margin: 0;
  font-size: var(--text-num-strong);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

/* 档位配色只用文字级令牌，并**同时给中文标签**——不靠颜色单独编码（色盲可读） */
.metrics-block__stat-value.is-caution {
  color: var(--color-danger-ink);
}

.metrics-block__stat-value.is-watch {
  color: var(--color-warning-ink);
}

.metrics-block__stat-tag {
  font-size: var(--text-label);
  font-weight: 600;
}

/* 风险偏好档位：与结构清单同一套四档词表（文字 + 颜色，不靠颜色单独编码） */
.metrics-block__band-tag {
  font-weight: 600;
}

.metrics-block__band-tag.is-alert {
  color: var(--color-danger-ink);
}

.metrics-block__band-tag.is-watch {
  color: var(--color-warning-ink);
}

.metrics-block__band-tag.is-ok {
  color: var(--text-primary);
}

.metrics-block__band-tag.is-unknown {
  color: var(--text-tertiary-ink);
}

.metrics-block__row {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
}

.metrics-block__name {
  font-weight: 600;
  color: var(--text-primary);
}

.metrics-block__value {
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.metrics-block__missing {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: 0;
  margin: 0;
  list-style: none;
}

@include bp.above("md") {
  .metrics-block__stats {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}
</style>
