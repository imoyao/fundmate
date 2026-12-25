<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerAttributionBlock } from "@/api/products";
import {
  FACTOR_DIRECTION_HINTS,
  FACTOR_LABELS,
  alphaTone,
  alphaToneText,
  betaBarPercent,
  betaMaxAbs,
  pctText,
  plainBasisText
} from "../deepModel";

/**
 * 风格敏感度 + 年化超额。
 *
 * **这张图不是「超额分解」**：后端只给 β 与 α，没给各风格参照的均值贡献。
 * 前端若用 β × 均值自己拼一条堆叠条，就是第二份口径，且与后端年化 α 必然对不上
 * （一个含股息漂移修正、一个不含）。所以如实画敏感度，α 单独做卡片。
 *
 * β 条从 0 中线向两侧延伸（不从最小值归一）：按最小值归一会把 −0.05 画成半格，
 * 读起来像「有一定暴露」，方向也看不出来。每条旁边直接写两端方向含义。
 */
const props = defineProps<{ block: ManagerAttributionBlock | null }>();

const rows = computed(() => {
  const betas = props.block?.betas;
  if (!betas) return [];
  const maxAbs = betaMaxAbs(betas);
  return FACTOR_LABELS.filter(f => betas[f.key] != null).map(f => ({
    key: f.key,
    label: f.label,
    value: betas[f.key],
    width: betaBarPercent(betas[f.key], maxAbs),
    t: props.block?.t_stats?.[f.key] ?? null,
    hint: FACTOR_DIRECTION_HINTS[f.key]
  }));
});

const alphaToneClass = computed(() => alphaTone(props.block));

const regressionTip = computed(() => {
  const b = props.block;
  if (!b) return "";
  const head = plainBasisText(b.basis);
  const meta = `R² = ${b.r2?.toFixed(2) ?? "—"}，样本 ${b.n ?? 0} 个交易日${
    b.sample_short ? "（样本偏少）" : ""
  }。敏感度是回归系数（β），不是收益贡献。`;
  return head ? `${head}。${meta}` : meta;
});

const shrinkageText = computed(() => {
  const s = props.block?.shrinkage;
  if (!s?.available) return "";
  return `${pctText(s.low_annual, 2, true)} ~ ${pctText(s.high_annual, 2, true)}`;
});
</script>

<template>
  <section class="dfac">
    <div class="dfac__head">
      <h4 class="dfac__title">风格敏感度</h4>
      <BasisTip :text="regressionTip" aria-label="风格敏感度口径说明" />
    </div>
    <p v-if="!block?.available" class="dfac__reason">
      {{ block?.reason || "暂无回归结果" }}
    </p>
    <template v-else>
      <div class="dfac__alpha" :class="`is-${alphaToneClass}`">
        <div class="dfac__alpha-main">
          <span class="dfac__alpha-value">{{
            pctText(block.alpha_annual, 2, true)
          }}</span>
          <span class="dfac__alpha-unit">年化超额</span>
        </div>
        <div class="dfac__alpha-meta">
          <span class="dfac__alpha-tag">{{ alphaToneText(block) }}</span>
          <span class="dfac__alpha-t">
            t = {{ block.alpha_t?.toFixed(2) ?? "—" }}
          </span>
        </div>
      </div>

      <ul class="dfac__bars">
        <li v-for="row in rows" :key="row.key" class="dfac__row">
          <div class="dfac__row-head">
            <span class="dfac__label">{{ row.label }}</span>
            <BasisTip
              v-if="row.hint"
              :text="row.hint.tip"
              :aria-label="`${row.label}说明`"
            />
            <span class="dfac__value">{{ row.value.toFixed(2) }}</span>
          </div>
          <span class="dfac__track">
            <span class="dfac__axis" />
            <span
              class="dfac__fill"
              :class="row.value >= 0 ? 'is-rise' : 'is-fall'"
              :style="{
                width: `${row.width}%`,
                [row.value >= 0 ? 'left' : 'right']: '50%'
              }"
            />
          </span>
          <div v-if="row.hint" class="dfac__ends">
            <span>{{ row.hint.left }}</span>
            <span>{{ row.hint.right }}</span>
          </div>
        </li>
      </ul>

      <!-- 收缩区间（#4042）：只回答「这点 α 有多少可能是运气」，不参与结论档位 -->
      <details v-if="block.shrinkage?.available" class="dfac__shrink">
        <summary class="dfac__shrink-summary">
          <span>超额稳健性（95% 参考区间）</span>
          <span class="dfac__shrink-tag">
            {{
              block.shrinkage.interval_includes_zero
                ? "区间跨 0，与运气无法区分"
                : "区间不含 0"
            }}
          </span>
          <span class="dfac__shrink-value">{{ shrinkageText }}</span>
        </summary>
        <p class="dfac__shrink-note">
          按保守假设折算后的 95%
          超额参考区间，用来看超额里有多少可能是运气；仅作敏感性检验，不参与结论。
        </p>
      </details>
      <p v-else-if="block.shrinkage?.reason" class="dfac__shrink-note">
        超额稳健性暂不可用：{{ block.shrinkage.reason }}
      </p>
    </template>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.dfac {
  margin-top: var(--space-5);
}

.dfac__head {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-2);
}

.dfac__title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.dfac__reason {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dfac__alpha {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3);
  margin-bottom: var(--space-3);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dfac__alpha-main {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
}

.dfac__alpha-value {
  font-size: var(--text-heading);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.1;
  color: var(--text-primary);
}

.dfac__alpha.is-positive .dfac__alpha-value {
  color: var(--color-rise-ink);
}

.dfac__alpha.is-negative .dfac__alpha-value {
  color: var(--color-fall-ink);
}

.dfac__alpha-unit {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dfac__alpha-meta {
  display: flex;
  gap: var(--space-2);
  align-items: center;
}

.dfac__alpha-tag {
  padding: 0 var(--space-2);
  font-size: var(--text-small);
  line-height: 22px;
  color: var(--brand-ink);
  background: var(--brand-100);
  border-radius: var(--radius-pill);
}

.dfac__alpha-t {
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.dfac__bars {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: 0;
  margin: 0;
  list-style: none;
}

.dfac__row {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.dfac__row-head {
  display: flex;
  gap: var(--space-1);
  align-items: center;
}

.dfac__label {
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dfac__value {
  margin-left: auto;
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.dfac__track {
  position: relative;
  height: 10px;
  background: var(--bg-subtle, var(--bg-card));
  border-radius: var(--radius-pill);
}

.dfac__axis {
  position: absolute;
  top: -2px;
  bottom: -2px;
  left: 50%;
  width: 1px;
  background: var(--border-light);
}

.dfac__fill {
  position: absolute;
  top: 0;
  bottom: 0;
  border-radius: var(--radius-pill);
}

.dfac__fill.is-rise {
  background: var(--color-rise);
}

.dfac__fill.is-fall {
  background: var(--color-fall);
}

.dfac__ends {
  display: flex;
  justify-content: space-between;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dfac__shrink {
  margin-top: var(--space-3);
  padding: var(--space-2) var(--space-3);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dfac__shrink-summary {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  align-items: baseline;
  font-size: var(--text-small);
  color: var(--text-secondary);
  cursor: pointer;

  &:focus-visible {
    outline: 2px solid var(--brand-700);
    outline-offset: 2px;
    border-radius: var(--radius-sm, 4px);
  }
}

.dfac__shrink-tag {
  color: var(--text-tertiary-ink);
}

.dfac__shrink-value {
  margin-left: auto;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.dfac__shrink-note {
  margin: var(--space-2) 0 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}
</style>
