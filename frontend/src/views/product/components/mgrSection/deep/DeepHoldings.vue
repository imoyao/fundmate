<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type {
  ManagerHoldingPenetrationItem,
  ManagerHoldingsBlock
} from "@/api/products/managerDeep";
import {
  concentrationBarPercent,
  holdingBasisLabel,
  pctText,
  plainBasisText
} from "../deepModel";

/**
 * 持仓穿透对照（#4041）：重仓股 vs 基准同期涨幅 + 集中度趋势。
 *
 * ## 为什么要有这一块
 *
 * 归因只说「超额来自哪些因子」，说不出「具体押注跑赢还是跑输」。这里把最新报告期的
 * 前十大逐只与**同一时间窗**的市场基准并排，答案立刻可读：是几只票赌赢了，还是分散拿到平均分。
 *
 * ## 三条显示纪律
 *
 * 1. **超额的正负用涨跌语义着色**（红涨绿跌），但**不出现买卖动作词**——这是诊断层；
 * 2. **缺行情的行显示原因**（`quote.reason`），不显示 0、不插值。整块覆盖率写在表头，
 *    低覆盖时用户一眼能看出「这不是全部」；
 * 3. **集中度每个点标披露口径与覆盖只数**：`top10`（季报前十大，10 只）与 `full`
 *    （半年报/年报全量，几十只）的「前十大合计」含义相同，但只数不同，必须看得见。
 */
const props = defineProps<{ block: ManagerHoldingsBlock | null }>();

const items = computed<ManagerHoldingPenetrationItem[]>(
  () => props.block?.items ?? []
);

const coverageText = computed(() => {
  const c = props.block?.quote_coverage;
  if (!c) return "";
  return `行情覆盖 ${c.covered}/${c.total}`;
});

const periods = computed(() => props.block?.concentration ?? []);

/** 集中度条形宽度：以本段最大值为满格（同一张图内相对可比，不跨基金比较） */
const maxRatio = computed(() =>
  Math.max(...periods.value.map(p => p.top10_ratio ?? 0), 1)
);

const barWidth = (value: number | null | undefined): number =>
  concentrationBarPercent(value, maxRatio.value);

const quoteText = (v: number | undefined): string => pctText(v, 2, true);

const quoteTone = (v: number | undefined): string => {
  if (v == null || !Number.isFinite(v)) return "is-flat";
  if (v > 0) return "is-rise";
  if (v < 0) return "is-fall";
  return "is-flat";
};

const basisTip = computed(() => plainBasisText(props.block?.basis_note));
</script>

<template>
  <section class="dhold">
    <div class="dhold__head">
      <h4 class="dhold__title">持仓穿透</h4>
      <BasisTip :text="basisTip" aria-label="持仓穿透口径说明" />
    </div>
    <p v-if="!block?.available" class="dhold__reason">
      {{ block?.reason || "暂无持仓披露" }}
    </p>
    <template v-else>
      <p class="dhold__lead">
        <span class="dhold__period">
          {{ block.period }} · {{ holdingBasisLabel(block.holding_basis) }}
        </span>
        <span class="dhold__meta">{{ coverageText }}</span>
        <span v-if="block.report_date" class="dhold__meta">
          披露日 {{ block.report_date }}
        </span>
      </p>

      <table class="detail-table dhold__table">
        <thead>
          <tr>
            <th scope="col">重仓股</th>
            <th scope="col" class="detail-table__num">占净值</th>
            <th scope="col" class="detail-table__num">同期涨幅</th>
            <th scope="col" class="detail-table__num">基准同期</th>
            <th scope="col" class="detail-table__num">超额</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in items" :key="item.stock_code">
            <td>
              <span class="dhold__name">{{ item.stock_name || "—" }}</span>
              <span class="dhold__code">{{ item.stock_code }}</span>
            </td>
            <td class="detail-table__num">
              {{ item.ratio_in_nv == null ? "—" : `${item.ratio_in_nv}%` }}
            </td>
            <template v-if="item.quote.available">
              <td
                class="detail-table__num"
                :class="quoteTone(item.quote.return_pct)"
              >
                {{ quoteText(item.quote.return_pct) }}
              </td>
              <td
                class="detail-table__num"
                :class="quoteTone(item.quote.benchmark_pct)"
              >
                {{ quoteText(item.quote.benchmark_pct) }}
              </td>
              <td
                class="detail-table__num"
                :class="quoteTone(item.quote.excess_pct)"
              >
                {{ quoteText(item.quote.excess_pct) }}
              </td>
            </template>
            <template v-else>
              <td class="detail-table__num dhold__missing" colspan="3">
                {{ item.quote.reason || "缺行情" }}
              </td>
            </template>
          </tr>
        </tbody>
      </table>

      <div v-if="periods.length" class="dhold__trend">
        <div class="dhold__subtitle-row">
          <p class="dhold__subtitle">前十大集中度趋势</p>
          <BasisTip
            v-if="block.concentration_note"
            :text="block.concentration_note"
            aria-label="集中度趋势口径说明"
          />
        </div>
        <ul class="dhold__bars">
          <li v-for="p in periods" :key="p.period" class="dhold__bar-row">
            <span class="dhold__bar-period">{{ p.period }}</span>
            <span class="dhold__bar-track">
              <span
                class="dhold__bar"
                :style="{ width: `${barWidth(p.top10_ratio)}%` }"
              />
            </span>
            <span class="dhold__bar-value">{{ p.top10_ratio ?? "—" }}%</span>
            <span class="dhold__bar-meta">
              {{ holdingBasisLabel(p.basis) }} · {{ p.stock_count }} 只
            </span>
          </li>
        </ul>
      </div>

      <ul v-if="block.skipped_periods?.length" class="dhold__skipped">
        <li v-for="s in block.skipped_periods" :key="s.period">
          {{ s.period }} 未计入趋势：{{ s.reason }}
        </li>
      </ul>
    </template>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.dhold {
  padding: var(--space-4);
  margin-top: var(--space-5);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dhold__head {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-1);
}

.dhold__title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.dhold__reason,
.dhold__skipped {
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dhold__lead {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
  margin: 0 0 var(--space-2);
}

.dhold__period {
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dhold__meta {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dhold__table {
  width: 100%;
  margin-top: var(--space-1);
}

.dhold__name {
  color: var(--text-primary);
}

.dhold__code {
  margin-left: var(--space-1);
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dhold__missing {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
  text-align: right;
}

.is-rise {
  color: var(--color-rise-ink);
}

.is-fall {
  color: var(--color-fall-ink);
}

.is-flat {
  color: var(--text-secondary);
}

.dhold__trend {
  margin-top: var(--space-3);
}

.dhold__subtitle-row {
  display: flex;
  gap: var(--space-1);
  align-items: center;
  margin-bottom: var(--space-2);
}

.dhold__subtitle {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-secondary);
}

.dhold__bars {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}

.dhold__bar-row {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr) 64px auto;
  gap: var(--space-2);
  align-items: center;
  font-size: var(--text-small);
}

.dhold__bar-period {
  color: var(--text-secondary);
}

.dhold__bar-track {
  height: 8px;
  background: var(--brand-100);
  border-radius: var(--radius-pill);
}

.dhold__bar {
  display: block;
  height: 100%;
  background: var(--brand-ink);
  border-radius: var(--radius-pill);
}

.dhold__bar-value {
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
  text-align: right;
}

.dhold__bar-meta {
  color: var(--text-tertiary-ink);
}
</style>
