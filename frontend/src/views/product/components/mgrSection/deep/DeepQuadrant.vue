<script setup lang="ts">
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerQuadrantBlock } from "@/api/products";
import {
  MIN_QUADRANT_MONTHS,
  excessColorVar,
  pctText,
  quadrantSparse
} from "../deepModel";

/**
 * 风格环境适应性（2×2 象限热力）。
 *
 * 用 grid 而不是图表库：两行两列的固定形状，为一个四格图引图表库还要重新对一遍
 * 颜色令牌，不划算。格子里的数是**月均超额**，颜色走涨跌令牌（0 归涨）。
 *
 * **均值必须与胜率并列**：实测有经理在「价值+大盘」格月均 +1.72% 但胜率仅 40%
 * ——只看均值会得出「他在这个环境也能赚」的反向结论。
 */
defineProps<{ block: ManagerQuadrantBlock | null }>();
</script>

<template>
  <section class="dquad">
    <h4 class="dquad__title">
      风格环境适应性
      <BasisTip
        text="月均超额为「该基金 − 偏股混合型基金指数」。均值与胜率必须一起看：少数月份大赚会把均值拉正，而胜率仍可能很低。"
        aria-label="风格环境适应性口径说明"
      />
    </h4>
    <p v-if="!block?.available" class="dquad__reason">
      {{ block?.reason || "暂无象限数据" }}
    </p>
    <template v-else>
      <div class="dquad__grid">
        <div
          v-for="cell in block.cells || []"
          :key="cell.key"
          class="dquad__cell"
          :class="{ 'is-sparse': quadrantSparse(cell) }"
        >
          <span class="dquad__label">{{ cell.label }}</span>
          <span
            class="dquad__value"
            :style="{ color: excessColorVar(cell.mean_excess) }"
          >
            {{ pctText(cell.mean_excess, 2, true) }}
          </span>
          <span class="dquad__meta">
            {{ cell.months }} 个月 · 胜率
            {{ cell.win_rate == null ? "—" : `${cell.win_rate.toFixed(0)}%` }}
          </span>
          <span v-if="quadrantSparse(cell)" class="dquad__sparse">
            样本偏少（&lt; {{ MIN_QUADRANT_MONTHS }} 月）
          </span>
        </div>
      </div>
    </template>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";
@use "@/style/breakpoints" as bp;

.dquad {
  margin-top: var(--space-5);
}

.dquad__title {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-primary);
}

.dquad__reason {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dquad__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
}

.dquad__cell {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-3);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dquad__cell.is-sparse {
  border-style: dashed;
}

.dquad__label {
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dquad__value {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
}

.dquad__meta,
.dquad__sparse {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

@include bp.below("sm") {
  .dquad__grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
