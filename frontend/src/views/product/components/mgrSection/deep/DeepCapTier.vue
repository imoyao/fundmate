<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerCapTierBlock } from "@/api/products";
import {
  capShareSegments,
  plainBasisText,
  suggestionText,
  tierLabel,
  tierSourceLabel
} from "../deepModel";

/**
 * 持仓市值风格（原「市值档」）。
 *
 * 只给一个「小盘」大字太单薄：用户看不出是「全部小微盘」还是「大盘为主、小盘略多」。
 * 后端已下发各层占比 `shares`，这里画成一条分层占比条 + 图例，档位结论与占比互相印证。
 */
const props = defineProps<{ block: ManagerCapTierBlock | null }>();

const segments = computed(() => capShareSegments(props.block?.shares));

const tierTip = computed(() => {
  const basis = plainBasisText(props.block?.basis);
  return (
    basis ||
    "按最新披露持仓中的 A 股仓位分层：大盘=沪深300、中盘=中证500、小盘=中证1000、微盘=中证2000及其他 A 股；占比按 A 股仓位归一。"
  );
});

const suggestText = computed(() => {
  const b = props.block;
  if (!b?.available) return "";
  if (b.source === "user") return "你认定的档位";
  if (b.threshold_met) return "按持仓占比自动判定";
  return `测算建议 ${tierLabel(b.inferred)} · ${suggestionText(b.confidence, b.threshold_met)}`;
});
</script>

<template>
  <section class="dct">
    <div class="dct__head">
      <h4 class="dct__title">持仓市值风格</h4>
      <BasisTip :text="tierTip" aria-label="市值风格判定说明" />
      <span v-if="block?.available" class="dct__chip">
        {{ tierSourceLabel(block.source) }}
      </span>
    </div>

    <p v-if="!block?.available" class="dct__hint">
      {{ block?.reason || "暂无持仓披露，无法判定市值档" }}
    </p>
    <template v-else>
      <div class="dct__main">
        <div class="dct__current">
          <span class="dct__value">{{ tierLabel(block.effective) }}</span>
          <span class="dct__note">{{ suggestText }}</span>
        </div>

        <div v-if="segments.length" class="dct__dist">
          <div class="dct__bar" role="img" aria-label="持仓市值分层占比">
            <span
              v-for="(seg, i) in segments"
              :key="seg.key"
              class="dct__seg"
              :class="`dct__seg--${i}`"
              :style="{ width: `${seg.percent}%` }"
              :title="`${seg.label} ${seg.value.toFixed(1)}%`"
            />
          </div>
          <ul class="dct__legend">
            <li
              v-for="(seg, i) in segments"
              :key="seg.key"
              class="dct__legend-item"
            >
              <span class="dct__dot" :class="`dct__seg--${i}`" />
              <span class="dct__legend-label">{{ seg.label }}</span>
              <span class="dct__legend-value">{{ seg.value.toFixed(1) }}%</span>
            </li>
          </ul>
        </div>
      </div>

      <p v-if="block.conflict" class="dct__warn">{{ block.conflict_note }}</p>
      <p v-else-if="block.user_note" class="dct__hint">
        你的依据：{{ block.user_note }}
      </p>
    </template>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.dct {
  margin-top: var(--space-6);
}

.dct__head {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-2);
}

.dct__title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.dct__chip {
  padding: 0 var(--space-2);
  margin-left: auto;
  font-size: var(--text-small);
  line-height: 22px;
  color: var(--brand-ink);
  background: var(--brand-100);
  border-radius: var(--radius-pill);
}

.dct__hint {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dct__warn {
  margin: var(--space-2) 0 0;
  font-size: var(--text-small);
  color: var(--color-fall-ink);
}

.dct__main {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3) var(--space-5);
  align-items: center;
  padding: var(--space-3);
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dct__current {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 96px;
}

.dct__value {
  font-size: var(--text-heading);
  font-weight: 600;
  line-height: 1.2;
  color: var(--text-primary);
}

.dct__note {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dct__dist {
  flex: 1 1 240px;
  min-width: 0;
}

.dct__bar {
  display: flex;
  height: 12px;
  overflow: hidden;
  background: var(--bg-soft);
  border-radius: var(--radius-pill);
}

.dct__seg {
  display: block;
  height: 100%;
}

.dct__seg--0 {
  background: var(--brand-800);
}

.dct__seg--1 {
  background: var(--brand-700);
}

.dct__seg--2 {
  background: var(--brand-500);
}

.dct__seg--3 {
  background: var(--brand-300);
}

.dct__legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  padding: 0;
  margin: var(--space-2) 0 0;
  list-style: none;
}

.dct__legend-item {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  font-size: var(--text-small);
}

.dct__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.dct__legend-label {
  color: var(--text-secondary);
}

.dct__legend-value {
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}
</style>
