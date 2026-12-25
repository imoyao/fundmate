<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerScaleTrendBlock } from "@/api/products/managerDeep";
import { pctText, scaleTrendGeometry } from "../deepModel";

/** 表头口径：解释归位到各列 ⓘ，不在表格下方铺常驻脚注 */
const BASIS_REPORT = "季报期末披露日；净资产与份额均取该报告期";
const BASIS_ASSETS = "季报期末净资产（亿元），与『当前估算』口径不同，不混用";
const BASIS_ALPHA =
  "截至报告期最近 252 个交易日三因子回归年化截距（与因子暴露块同源）";
const BASIS_FLOW =
  "净流入 = 期间申购 − 赎回，分母为上期末总份额（正数=净流入）";

/**
 * 规模稀释 × 资金流双轴图（S5）。
 *
 * 柱=季报期末净资产（亿元，从 0 基线起），线=滚动 52 周三因子年化 α（%，0 中线）。
 * 两者共用后端同一份因子回归口径——前端只画，不重算 α。
 *
 * 红正绿负遵循 A 股涨跌语义；α 折线本身用墨色，避免把「跨 0 的一段」笼统涂成一种颜色，
 * 每个节点的圆点按正负着色。缺 α 的点直接断线，不跨缺口插值制造假趋势。
 */
const props = defineProps<{ block: ManagerScaleTrendBlock | null }>();

const WIDTH = 600;
const HEIGHT = 150;

const points = computed(() => props.block?.points ?? []);
const geometry = computed(() =>
  scaleTrendGeometry(points.value, WIDTH, HEIGHT)
);

const alphaDots = computed(() => {
  const step =
    points.value.length > 1 ? (WIDTH - 28) / (points.value.length - 1) : 0;
  return points.value
    .map((p, i) => ({
      x: 14 + i * step,
      y:
        geometry.value.zeroY -
        ((p.rolling_alpha_annual ?? 0) / geometry.value.maxAlphaAbs) *
          ((HEIGHT - 28) / 2),
      value: p.rolling_alpha_annual
    }))
    .filter(d => d.value != null && Number.isFinite(d.value));
});

const recent = computed(() => points.value.slice(-8).reverse());
</script>

<template>
  <section class="dstrend">
    <h4 class="dstrend__title">规模稀释与资金流</h4>
    <p v-if="!block?.available" class="dstrend__reason">
      {{ block?.reason || "暂无季频规模与份额数据" }}
    </p>
    <template v-else>
      <p v-if="!block.alpha_available" class="dstrend__reason">
        {{ block.reason }}
      </p>
      <div class="dstrend__chart">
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
            v-for="(dot, i) in alphaDots"
            :key="`dot-${i}`"
            :cx="dot.x"
            :cy="dot.y"
            r="2.6"
            :class="dot.value! >= 0 ? 'is-rise' : 'is-fall'"
          />
        </svg>
      </div>
      <p class="dstrend__legend">
        柱=期末净资产（亿元，峰值 {{ geometry.maxAssets.toFixed(2) }}，从 0
        起）； 线=滚动 52 周年化 α（%，0 中线，红正绿负，峰值 ±{{
          geometry.maxAlphaAbs.toFixed(0)
        }}%）。
      </p>

      <div v-if="recent.length" class="dstrend__table-wrap">
        <table class="detail-table detail-table--fixed dstrend__table">
          <thead>
            <tr>
              <th>
                报告期
                <BasisTip :text="BASIS_REPORT" aria-label="报告期口径说明" />
              </th>
              <th class="detail-table__num">
                净资产(亿)
                <BasisTip :text="BASIS_ASSETS" aria-label="净资产口径说明" />
              </th>
              <th class="detail-table__num">
                滚动 α
                <BasisTip :text="BASIS_ALPHA" aria-label="滚动 α 口径说明" />
              </th>
              <th class="detail-table__num">
                份额净流入
                <BasisTip :text="BASIS_FLOW" aria-label="份额净流入口径说明" />
              </th>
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

.dstrend__title {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-primary);
}

.dstrend__reason,
.dstrend__legend {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dstrend__legend {
  margin-top: var(--space-1);
}

.dstrend__chart {
  padding: var(--space-2);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dstrend__svg {
  display: block;
  width: 100%;
  height: auto;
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
