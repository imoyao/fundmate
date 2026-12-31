<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerScaleTrendBlock } from "@/api/products/managerDeep";
import { pctText, plainBasisText, scaleTrendGeometry } from "../deepModel";

/**
 * 规模稀释 × 资金流双轴图（S5）。
 *
 * 柱=季报期末净资产（亿元，从 0 基线起），线=滚动 52 周风格调整后年化超额（%，0 中线）。
 * 两者共用后端同一份回归口径——前端只画，不重算 α。
 *
 * 红正绿负遵循 A 股涨跌语义；α 折线本身用墨色，避免把「跨 0 的一段」笼统涂成一种颜色，
 * 每个节点的圆点按正负着色。前几期因滚动窗口不足算不出 α，直接从首个有 α 的
 * 报告期起画；中途缺 α 的点直接断线，不跨缺口插值制造假趋势。
 */
const props = defineProps<{ block: ManagerScaleTrendBlock | null }>();

const WIDTH = 600;
const HEIGHT = 150;

const points = computed(() => props.block?.points ?? []);

/**
 * 滚动 α 需要最近 252 个共同交易日中至少 200 天，前几条季报天然算不出 α。
 * 这些期只画柱子会让折线悬在右半边、左半边像「没数据」，因此有 α 时直接从
 * 第一期有 α 的报告期起画，柱与线共用同一段横轴。
 */
const plotted = computed(() => {
  const all = points.value;
  if (!props.block?.alpha_available) return all;
  const first = all.findIndex(
    p =>
      p.rolling_alpha_annual != null && Number.isFinite(p.rolling_alpha_annual)
  );
  return first > 0 ? all.slice(first) : all;
});

const geometry = computed(() =>
  scaleTrendGeometry(plotted.value, WIDTH, HEIGHT)
);

const recent = computed(() => plotted.value.slice(-8).reverse());
const firstDate = computed(() => plotted.value[0]?.report_date || "");
const lastDate = computed(
  () => plotted.value[plotted.value.length - 1]?.report_date || ""
);

const basisTip = computed(
  () =>
    plainBasisText(props.block?.basis) ||
    "柱为季报期末净资产（亿元，从 0 起）；线为滚动 52 周年化超额（%，0 中线）；缺数据点断开不插值。"
);
</script>

<template>
  <section class="dstrend">
    <div class="dstrend__head">
      <h4 class="dstrend__title">规模稀释与资金流</h4>
      <BasisTip :text="basisTip" aria-label="规模与资金流口径说明" />
    </div>
    <p v-if="!block?.available" class="dstrend__reason">
      {{ block?.reason || "暂无季频规模与份额数据" }}
    </p>
    <template v-else>
      <p v-if="!block.alpha_available" class="dstrend__reason">
        {{ block.reason }}
      </p>
      <div v-if="plotted.length" class="dstrend__chart">
        <div class="dstrend__legend">
          <span class="dstrend__legend-item">
            <span class="dstrend__swatch dstrend__swatch--bar" />
            期末净资产（亿元）
          </span>
          <span class="dstrend__legend-item">
            <span class="dstrend__swatch dstrend__swatch--line" />
            滚动 52 周年化超额（%，圆点红正绿负）
          </span>
        </div>
        <svg
          :viewBox="`0 0 ${WIDTH} ${HEIGHT}`"
          class="dstrend__svg"
          role="img"
          aria-label="期末净资产柱状与滚动 52 周年化超额折线"
        >
          <line
            :x1="14"
            :x2="WIDTH - 14"
            :y1="geometry.zeroY"
            :y2="geometry.zeroY"
            class="dstrend__zero"
          />
          <rect
            v-for="(bar, i) in geometry.assets"
            :key="`bar-${i}`"
            :x="bar.x"
            :y="bar.y"
            :width="bar.width"
            :height="bar.height"
            class="dstrend__bar"
          />
          <path
            v-for="(d, i) in geometry.alphaSegments"
            :key="`seg-${i}`"
            :d="d"
            class="dstrend__line"
          />
          <circle
            v-for="(dot, i) in geometry.alphaDots"
            :key="`dot-${i}`"
            :cx="dot.x"
            :cy="dot.y"
            r="2.6"
            :class="dot.value >= 0 ? 'is-rise' : 'is-fall'"
          />
        </svg>
        <div v-if="firstDate && lastDate" class="dstrend__axis-labels">
          <span>{{ firstDate }}</span>
          <span>{{ lastDate }}</span>
        </div>
      </div>

      <div v-if="recent.length" class="dstrend__table-wrap">
        <table class="detail-table detail-table--fixed dstrend__table">
          <thead>
            <tr>
              <th>报告期</th>
              <th class="detail-table__num">净资产(亿)</th>
              <th class="detail-table__num">滚动超额</th>
              <th class="detail-table__num">份额净流入</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="p in recent" :key="p.report_date">
              <td>{{ p.report_date }}</td>
              <td class="detail-table__num">
                {{ p.net_assets == null ? "—" : p.net_assets.toFixed(2) }}
              </td>
              <td
                class="detail-table__num"
                :class="
                  p.rolling_alpha_annual == null
                    ? ''
                    : p.rolling_alpha_annual >= 0
                      ? 'is-rise'
                      : 'is-fall'
                "
              >
                {{ pctText(p.rolling_alpha_annual, 2, true) }}
              </td>
              <td class="detail-table__num">
                {{ pctText(p.net_flow_pct, 1, true) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.dstrend {
  margin-top: var(--space-5);
}

.dstrend__head {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-2);
}

.dstrend__title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.dstrend__reason {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dstrend__chart {
  padding: var(--space-3);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dstrend__legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  margin-bottom: var(--space-2);
}

.dstrend__legend-item {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dstrend__swatch {
  display: inline-block;
  width: 12px;
  height: 8px;
  border-radius: 2px;
}

.dstrend__swatch--bar {
  background: var(--brand-100);
  border: 1px solid var(--border-light);
}

.dstrend__swatch--line {
  width: 14px;
  height: 2px;
  background: var(--text-primary);
}

.dstrend__svg {
  display: block;
  width: 100%;
  height: auto;
}

.dstrend__axis-labels {
  display: flex;
  justify-content: space-between;
  margin-top: var(--space-1);
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.dstrend__zero {
  stroke: var(--border-light);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}

.dstrend__bar {
  fill: var(--brand-100);
}

.dstrend__line {
  fill: none;
  stroke: var(--text-primary);
  stroke-width: 1.6;
}

.dstrend__svg circle.is-rise {
  fill: var(--color-rise-ink);
}

.dstrend__svg circle.is-fall {
  fill: var(--color-fall-ink);
}

.dstrend__table-wrap {
  margin-top: var(--space-3);
  overflow-x: auto;
}

/* 宽度 / 字号 / padding / 分隔线 / 表头 / 数字列对齐全部来自 `.detail-table`，
   这里只补数据行的字色与涨跌色（共享约定见 style/_detail-table.scss）。 */
.dstrend__table td {
  color: var(--text-secondary);
}

.dstrend__table td.is-rise {
  color: var(--color-rise-ink);
}

.dstrend__table td.is-fall {
  color: var(--color-fall-ink);
}
</style>
