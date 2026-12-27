<script setup lang="ts">
import { LEGEND } from "./allocModel";
import BasisTip from "@/components/BasisTip/index.vue";

/**
 * 相关性档位图例（#980 拆分）。
 *
 * 原实现把定性文案（明显联动 / 反向对冲…）重复写进每一行，行内只剩数字与样本数。
 * 收敛到图例后，行里读「数值」，图例里读「含义」，两处都不挤。
 */
</script>

<template>
  <ul class="pro-alloc__legend" aria-label="相关性档位图例">
    <li v-for="item in LEGEND" :key="item.tier" class="pro-alloc__legend-item">
      <span
        class="pro-alloc__legend-chip"
        :class="`pro-alloc__legend-chip--${item.tier}`"
        >{{ item.label }}</span
      >
      <span>{{ item.text }}</span>
    </li>
    <!-- 档位阈值说明收进图例末尾的问号（#1864）；条形的「0 轴」已随 2026-12-26 去条形一起删掉 -->
    <li class="pro-alloc__legend-note">
      <BasisTip
        text="档位按 Pearson 相关系数 ρ（取值区间 [−1, +1]）分：ρ ≥ 0.8 集中、0.4–0.8 联动、ρ ≤ −0.4 对冲、|ρ| < 0.4 弱。"
        aria-label="相关性图例说明"
      />
    </li>
  </ul>
</template>

<style scoped>
/* ===== 图例（#2400）：每行重复的定性文案收敛到此 ===== */
.pro-alloc__legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  align-items: center;
  padding: 0;
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
  list-style: none;
}

.pro-alloc__legend-item {
  display: inline-flex;
  gap: var(--space-2);
  align-items: center;
}

/* 档位短标签（与表格行内同一套语言）；四档跨色相：红 / 橙 / 靛蓝 / 灰 */
.pro-alloc__legend-chip {
  flex-shrink: 0;
  padding: 0 6px;
  font-size: var(--text-label);
  font-weight: 600;
  line-height: 18px;
  color: var(--color-neutral);
  background: var(--bg-soft);
  border-radius: var(--radius-xs);
}

.pro-alloc__legend-chip--danger {
  color: var(--color-danger);
  background: var(--color-danger-20);
}

.pro-alloc__legend-chip--warn {
  color: var(--color-warning-ink);
  background: var(--color-warning-10);
}

.pro-alloc__legend-chip--hedge {
  color: var(--color-primary-ink);
  background: var(--color-primary-10);
}

.pro-alloc__legend-note {
  color: var(--text-tertiary-ink);
}
</style>
