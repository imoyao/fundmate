<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerDrawdownBlock } from "@/api/products";
import { anchorThresholdText, pctText, plainBasisText } from "../deepModel";

/**
 * 回撤特征 + 历史锚点。
 *
 * 「锚点」回答的是一个具体问题：**上次跌到这个程度之后，又跌了多少、多久回来**。
 * `occurrences` 必须展示——一个经理一生可能只有 2~3 次，n=1 的外推是叙事不是统计，
 * 所以只有 1 次时要直接说出来，不能让用户把它读成「历史上每次都这样」。
 */
const props = defineProps<{ block: ManagerDrawdownBlock | null }>();

const basisTip = computed(
  () =>
    plainBasisText(props.block?.basis) ||
    "回撤按累计净值计算（分红不制造假跌幅）；修复用时从谷值算到重新回到前高。"
);

const maxCaption = computed(() => {
  const b = props.block;
  if (!b) return "";
  if (b.peak_date && b.trough_date) {
    return `${b.peak_date} → ${b.trough_date}`;
  }
  return "窗口内最深一次";
});

const recoverCaption = computed(() => {
  const b = props.block;
  if (!b) return "";
  if (b.recover_days == null) return "";
  if (b.recovery_date) return `${b.trough_date || "谷值"} → ${b.recovery_date}`;
  return "从谷值回到前高";
});
</script>

<template>
  <section class="ddd">
    <div class="ddd__head">
      <h4 class="ddd__title">回撤特征</h4>
      <BasisTip :text="basisTip" aria-label="回撤口径说明" />
    </div>
    <p v-if="!block?.available" class="ddd__reason">
      {{ block?.reason || "暂无回撤数据" }}
    </p>
    <template v-else>
      <div class="ddd__grid">
        <div class="ddd__item">
          <span class="ddd__label">最大回撤</span>
          <span class="ddd__value is-fall">{{
            pctText(block.max_drawdown)
          }}</span>
          <span class="ddd__meta">{{ maxCaption }}</span>
        </div>
        <div class="ddd__item">
          <span class="ddd__label">当前回撤</span>
          <span class="ddd__value">{{ pctText(block.current_drawdown) }}</span>
          <span class="ddd__meta">相对窗口内前高</span>
        </div>
        <div class="ddd__item">
          <span class="ddd__label">修复用时</span>
          <span class="ddd__value">
            {{
              block.recover_days == null
                ? "尚未收复"
                : `${block.recover_days} 天`
            }}
          </span>
          <span class="ddd__meta">{{ recoverCaption }}</span>
        </div>
      </div>

      <div
        v-if="
          block.anchor &&
          block.anchor.first_date &&
          block.anchor.occurrences > 0
        "
        class="ddd__anchor"
      >
        <div class="ddd__anchor-head">
          <span class="ddd__anchor-title">
            {{ anchorThresholdText(block.anchor.threshold) }}
          </span>
          <span v-if="block.anchor.occurrences === 1" class="ddd__anchor-tag">
            样本仅 1 次 · 个案而非规律
          </span>
        </div>
        <p class="ddd__anchor-text">
          首次在 {{ block.anchor.first_date || "—" }} 跌破，之后又跌
          {{ pctText(Math.abs(block.anchor.further_drawdown)) }}；历史共触及
          {{ block.anchor.occurrences }} 次。
        </p>
      </div>
    </template>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";
@use "@/style/breakpoints" as bp;

.ddd {
  margin-top: var(--space-5);
}

.ddd__head {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-2);
}

.ddd__title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.ddd__reason {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.ddd__grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-2);
}

.ddd__item {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-3);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.ddd__label,
.ddd__meta {
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.ddd__meta {
  color: var(--text-tertiary-ink);
}

.ddd__value {
  font-size: var(--text-heading);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
  color: var(--text-primary);
}

.ddd__value.is-fall {
  color: var(--color-fall-ink);
}

.ddd__anchor {
  padding: var(--space-3);
  margin-top: var(--space-2);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.ddd__anchor-head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
  align-items: center;
}

.ddd__anchor-title {
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.ddd__anchor-tag {
  padding: 0 var(--space-2);
  font-size: var(--text-small);
  line-height: 20px;
  color: var(--text-tertiary-ink);
  background: var(--bg-soft);
  border-radius: var(--radius-pill);
}

.ddd__anchor-text {
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
  line-height: 1.6;
  color: var(--text-secondary);
}

@include bp.below("sm") {
  .ddd__grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
