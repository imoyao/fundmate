<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerQuadrantBlock, ManagerQuadrantCell } from "@/api/products";
import {
  MIN_QUADRANT_MONTHS,
  bestQuadrantKey,
  excessColorVar,
  orderedQuadrantCells,
  pctText,
  plainBasisText,
  quadrantSparse
} from "../deepModel";

/**
 * 风格适应（2×2 象限热力）。
 *
 * 用 grid 而不是图表库：两行两列的固定形状，为一个四格图引图表库还要重新对一遍
 * 颜色令牌，不划算。格子里的数是**月均超额**，颜色走涨跌令牌（0 归涨）。
 *
 * **均值必须与胜率并列**：实测有经理在「价值+大盘」格月均 +1.72% 但胜率仅 40%
 * ——只看均值会得出「他在这个环境也能赚」的反向结论。
 *
 * 只给「最适应」一格加柔和红调色块：样本充足（≥ MIN_QUADRANT_MONTHS）且月均超额
 * 为正的前提下取四格最高者；不适应阈值尚未定，不臆造标记。
 *
 * 行轴 = 小盘 / 大盘，列轴 = 成长 / 价值：没有轴的四格图读起来只是四个方块，
 * 用户得逐个读标签才知道自己在看哪个象限。
 */
const props = defineProps<{ block: ManagerQuadrantBlock | null }>();

const ordered = computed<Array<ManagerQuadrantCell | null>>(() =>
  orderedQuadrantCells(props.block?.cells)
);

const rows = computed(() => [
  { label: "小盘", cells: ordered.value.slice(0, 2) },
  { label: "大盘", cells: ordered.value.slice(2, 4) }
]);

const cols = ["成长", "价值"];

const bestKey = computed(() => bestQuadrantKey(props.block?.cells));

const quadTip = computed(() => {
  const basis = plainBasisText(props.block?.basis);
  const tail =
    "月均超额 = 基金 − 基准；均值需与胜率同看，样本不足的格子已标出。";
  return basis ? `${basis}。${tail}` : tail;
});
</script>

<template>
  <section class="dquad">
    <div class="dquad__head">
      <h4 class="dquad__title">风格适应</h4>
      <BasisTip :text="quadTip" aria-label="风格适应说明" />
    </div>
    <p v-if="!block?.available" class="dquad__reason">
      {{ block?.reason || "暂无象限数据" }}
    </p>
    <template v-else>
      <div class="dquad__matrix">
        <span class="dquad__corner" aria-hidden="true" />
        <span
          v-for="col in cols"
          :key="col"
          class="dquad__axis dquad__axis--col"
        >
          {{ col }}
        </span>
        <template v-for="row in rows" :key="row.label">
          <span class="dquad__axis dquad__axis--row">{{ row.label }}</span>
          <template v-for="(cell, ci) in row.cells" :key="`${row.label}-${ci}`">
            <div
              v-if="cell"
              class="dquad__cell"
              :class="{
                'is-sparse': quadrantSparse(cell),
                'is-best': cell.key === bestKey
              }"
              :aria-label="`${cell.label}：月均超额 ${pctText(cell.mean_excess, 2, true)}${cell.key === bestKey ? '，最适应' : ''}`"
            >
              <span v-if="cell.key === bestKey" class="dquad__best-tag">
                最适应
              </span>
              <span
                class="dquad__value"
                :style="{ color: excessColorVar(cell.mean_excess) }"
              >
                {{ pctText(cell.mean_excess, 2, true) }}
              </span>
              <span class="dquad__meta">
                {{ cell.months }} 个月 · 胜率
                {{
                  cell.win_rate == null ? "—" : `${cell.win_rate.toFixed(0)}%`
                }}
              </span>
              <span v-if="quadrantSparse(cell)" class="dquad__sparse">
                样本偏少（&lt; {{ MIN_QUADRANT_MONTHS }} 月）
              </span>
            </div>
            <div v-else class="dquad__cell is-empty">
              <span class="dquad__meta">暂无样本</span>
            </div>
          </template>
        </template>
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

.dquad__head {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-2);
}

.dquad__title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.dquad__reason {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dquad__matrix {
  display: grid;
  grid-template-columns: 36px repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
  align-items: stretch;
}

.dquad__corner {
  display: block;
}

.dquad__axis {
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dquad__axis--col {
  padding-bottom: 2px;
}

.dquad__axis--row {
  letter-spacing: 2px;
  writing-mode: vertical-rl;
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

/* 最适应：柔和品牌红调色块，只标相对最强的那一格；不承载涨跌语义 */
.dquad__cell.is-best {
  background: color-mix(in srgb, var(--brand-700) 10%, var(--bg-card));
  border-color: color-mix(in srgb, var(--brand-700) 32%, var(--border-light));
}

.dquad__best-tag {
  align-self: flex-start;
  padding: 0 var(--space-1);
  font-size: var(--text-small);
  color: var(--brand-700);
  border: 1px solid color-mix(in srgb, var(--brand-700) 40%, transparent);
  border-radius: var(--radius-pill);
}

.dquad__cell.is-sparse,
.dquad__cell.is-empty {
  border-style: dashed;
}

.dquad__cell.is-empty {
  align-items: center;
  justify-content: center;
}

.dquad__value {
  font-size: var(--text-heading);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
}

.dquad__meta,
.dquad__sparse {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

@include bp.below("sm") {
  .dquad__matrix {
    grid-template-columns: 28px repeat(2, minmax(0, 1fr));
    gap: var(--space-1);
  }

  .dquad__cell {
    padding: var(--space-2);
  }
}
</style>
