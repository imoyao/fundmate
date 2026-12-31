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
 * 持仓穿透：按现有披露数据给出「重仓股 + 占净值」与「前十大集中度趋势」。
 *
 * ## 为什么先不出同期涨幅
 *
 * 本地 `price_history` 只收录自选/持仓标的（315 个 symbol），与 4563 只基金重仓股
 * 仅 58 只偶发重合。直接开对照列会让一只基金的前十大变成「仅第一行有涨幅，其余九行
 * 长句缺行情」的半截表——这不是诊断，是数据缺口伪装成结论。
 *
 * 行情对照的模板与判据完整保留，由 `QUOTE_COMPARE_ENABLED` 关闭；等个股日线回填后
 * 打开开关即可，不改结构、不重写口径。
 *
 * ## 展示纪律
 *
 * 1. 同一事实只出现一次：报告期进标题，覆盖率与缺行情说明只随行情列出现；
 * 2. 占比条与数字同行，按本表最大占比归一（同表内相对可比，不跨基金比较）；
 * 3. 集中度逐点标披露口径与覆盖只数，`top10` 与 `full` 不得混成看不出差别的线；
 * 4. 未计入趋势的期次属审计证据，折叠在 `<details>` 里，不常驻正文。
 */
const QUOTE_COMPARE_ENABLED = false;

const props = defineProps<{ block: ManagerHoldingsBlock | null }>();

const items = computed<ManagerHoldingPenetrationItem[]>(
  () => props.block?.items ?? []
);

/** 行情对照在日线回填前关闭；打开后仍逐只如实标缺口，不插值 */
const showQuotes = computed(
  () => QUOTE_COMPARE_ENABLED && (props.block?.quote_coverage?.covered ?? 0) > 0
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

/** 个股占净值条：以本表最大占比为满格，几何走同一纯函数 */
const maxItemRatio = computed(() =>
  Math.max(...items.value.map(i => i.ratio_in_nv ?? 0), 0.01)
);

const itemBarWidth = (value: number | null | undefined): number =>
  concentrationBarPercent(value, maxItemRatio.value);

const quoteText = (v: number | undefined): string => pctText(v, 2, true);

const quoteTone = (v: number | undefined): string => {
  if (v == null || !Number.isFinite(v)) return "is-flat";
  if (v > 0) return "is-rise";
  if (v < 0) return "is-fall";
  return "is-flat";
};

const basisTip = computed(() =>
  showQuotes.value
    ? plainBasisText(props.block?.basis_note)
    : "占净值比取最新披露的前十大持仓；趋势按报告期排列，逐点标出披露口径与覆盖只数"
);
</script>

<template>
  <section class="dhold">
    <div class="dhold__head">
      <h4 class="dhold__title">持仓穿透</h4>
      <BasisTip :text="basisTip" aria-label="持仓穿透口径说明" />
      <span v-if="block?.available" class="dhold__period">
        {{ block.period }} · {{ holdingBasisLabel(block.holding_basis) }}
      </span>
      <span v-if="showQuotes && coverageText" class="dhold__meta">
        {{ coverageText }}
      </span>
      <span v-else-if="block?.available" class="dhold__meta">
        同期涨幅待行情补齐
      </span>
    </div>
    <p v-if="!block?.available" class="dhold__reason">
      {{ block?.reason || "暂无持仓披露" }}
    </p>
    <template v-else>
      <table class="detail-table dhold__table">
        <thead>
          <tr>
            <th scope="col">重仓股</th>
            <th scope="col" class="detail-table__num">占净值</th>
            <template v-if="showQuotes">
              <th scope="col" class="detail-table__num">同期涨幅</th>
              <th scope="col" class="detail-table__num">基准同期</th>
              <th scope="col" class="detail-table__num">超额</th>
            </template>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in items" :key="item.stock_code">
            <td>
              <span class="dhold__name">{{ item.stock_name || "—" }}</span>
              <span class="dhold__code">{{ item.stock_code }}</span>
            </td>
            <td class="detail-table__num dhold__ratio">
              <span class="dhold__ratio-track">
                <span
                  class="dhold__ratio-fill"
                  :style="{ width: `${itemBarWidth(item.ratio_in_nv)}%` }"
                />
              </span>
              <span class="dhold__ratio-value">
                {{ item.ratio_in_nv == null ? "—" : `${item.ratio_in_nv}%` }}
              </span>
            </td>
            <template v-if="showQuotes">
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

      <details v-if="block.skipped_periods?.length" class="dhold__skipped">
        <summary>{{ block.skipped_periods.length }} 期未计入趋势</summary>
        <ul>
          <li v-for="s in block.skipped_periods" :key="s.period">
            {{ s.period }}：{{ s.reason }}
          </li>
        </ul>
      </details>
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
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
  margin-bottom: var(--space-2);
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

.dhold__skipped {
  summary {
    cursor: pointer;
  }

  ul {
    padding-left: var(--space-4);
  }
}

.dhold__period {
  margin-left: auto;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dhold__meta {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dhold__table {
  width: 100%;
}

.dhold__name {
  color: var(--text-primary);
}

.dhold__code {
  margin-left: var(--space-1);
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dhold__ratio {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: flex-end;
}

.dhold__ratio-track {
  width: 48px;
  height: 6px;
  background: var(--brand-100);
  border-radius: var(--radius-pill);
}

.dhold__ratio-fill {
  display: block;
  height: 100%;
  background: var(--brand-ink);
  border-radius: var(--radius-pill);
}

.dhold__ratio-value {
  min-width: 44px;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
  text-align: right;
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
