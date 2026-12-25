<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerAttributionBlock } from "@/api/products";
import {
  FACTOR_LABELS,
  alphaTone,
  alphaToneText,
  betaBarPercent,
  betaMaxAbs,
  pctText
} from "../deepModel";

/**
 * 因子暴露 + α 徽标。
 *
 * **这张图不是「超额分解」**：后端只给 β 与 α，没给各因子腿的均值贡献。
 * 前端若用 β × 均值自己拼一条堆叠条，就是第二份口径，且与后端年化 α 必然对不上
 * （一个含股息漂移修正、一个不含）。所以如实画暴露，α 单独做徽标。
 *
 * β 条从 0 中线向两侧延伸（不从最小值归一）：按最小值归一会把 −0.05 画成半格，
 * 读起来像「有一定暴露」，方向也看不出来。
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
    t: props.block?.t_stats?.[f.key] ?? null
  }));
});
</script>

<template>
  <section class="dfac">
    <h4 class="dfac__title">
      因子暴露
      <BasisTip
        text="暴露为回归系数（β），不是收益贡献；β 条从 0 中线向两侧延伸，α 为三因子回归年化截距。"
        aria-label="因子暴露口径说明"
      />
    </h4>
    <p v-if="!block?.available" class="dfac__reason">
      {{ block?.reason || "暂无回归结果" }}
    </p>
    <template v-else>
      <div class="dfac__alpha" :class="`is-${alphaTone(block)}`">
        <span class="dfac__alpha-value">{{
          pctText(block.alpha_annual, 2, true)
        }}</span>
        <span class="dfac__alpha-label">
          年化超额（α）· t={{ block.alpha_t?.toFixed(2) ?? "—" }} ·
          {{ alphaToneText(block) }}
        </span>
      </div>
      <ul class="dfac__bars">
        <li v-for="row in rows" :key="row.key" class="dfac__row">
          <span class="dfac__label">{{ row.label }}</span>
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
          <span class="dfac__value">{{ row.value.toFixed(2) }}</span>
        </li>
      </ul>
      <p class="dfac__note">
        R²={{ block.r2?.toFixed(2) ?? "—" }} · 样本 {{ block.n }} 个交易日{{
          block.sample_short ? "（样本偏少）" : ""
        }}
      </p>
      <!-- 收缩区间（#4042）：只回答「这点 α 有多少可能是运气」，不参与结论档位 -->
      <p v-if="block.shrinkage?.available" class="dfac__shrink">
        收缩区间（先验 σ={{ pctText(block.shrinkage.prior_sd_annual, 0) }}）：
        {{ pctText(block.shrinkage.low_annual, 2, true) }} ~
        {{ pctText(block.shrinkage.high_annual, 2, true) }} ·
        {{
          block.shrinkage.interval_includes_zero
            ? "区间跨 0，与运气无法区分"
            : "区间不含 0"
        }}（仅敏感性检验，不参与结论）
      </p>
      <p v-else-if="block.shrinkage?.reason" class="dfac__shrink">
        收缩区间不可用：{{ block.shrinkage.reason }}
      </p>
    </template>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.dfac {
  margin-top: var(--space-5);
}

.dfac__title {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-primary);
}

.dfac__reason,
.dfac__note {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dfac__note {
  margin-top: var(--space-2);
}

.dfac__shrink {
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dfac__alpha {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  align-items: baseline;
  margin-bottom: var(--space-3);
}

.dfac__alpha-value {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
}

.dfac__alpha.is-positive .dfac__alpha-value {
  color: var(--color-rise-ink);
}

.dfac__alpha.is-negative .dfac__alpha-value {
  color: var(--color-fall-ink);
}

.dfac__alpha-label {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dfac__bars {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}

.dfac__row {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr) 48px;
  gap: var(--space-2);
  align-items: center;
}

.dfac__label,
.dfac__value {
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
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
</style>
