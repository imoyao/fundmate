<script setup lang="ts">
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerDrawdownBlock } from "@/api/products";
import { pctText } from "../deepModel";

/**
 * 回撤特征 + 历史锚点。
 *
 * 「锚点」回答的是一个具体问题：**上次跌到这个程度之后，又跌了多少、多久回来**。
 * `occurrences` 必须展示——一个经理一生可能只有 2~3 次，n=1 的外推是叙事不是统计，
 * 所以只有 1 次时要直接说出来，不能让用户把它读成「历史上每次都这样」。
 */
defineProps<{ block: ManagerDrawdownBlock | null }>();
</script>

<template>
  <section class="ddd">
    <h4 class="ddd__title">
      回撤特征
      <BasisTip
        v-if="block?.basis"
        :text="block.basis"
        aria-label="回撤特征口径说明"
      />
    </h4>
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
        </div>
        <div class="ddd__item">
          <span class="ddd__label">当前回撤</span>
          <span class="ddd__value">{{ pctText(block.current_drawdown) }}</span>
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
        </div>
      </div>
      <p v-if="block.anchor" class="ddd__note">
        首次跌破 {{ pctText(block.anchor.threshold * 100) }} 是在
        {{ block.anchor.first_date || "—" }}，之后又跌
        {{ pctText(Math.abs(block.anchor.further_drawdown)) }}；历史共触及
        {{ block.anchor.occurrences }} 次{{
          block.anchor.occurrences <= 1
            ? "（样本仅 1 次，属个案而非规律）"
            : ""
        }}。
      </p>
    </template>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";
@use "@/style/breakpoints" as bp;

.ddd {
  margin-top: var(--space-5);
}

.ddd__title {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-primary);
}

.ddd__reason,
.ddd__note {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.ddd__note {
  margin-top: var(--space-2);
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
  border-radius: var(--radius-md);
}

.ddd__label {
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.ddd__value {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
}

.ddd__value.is-fall {
  color: var(--color-fall-ink);
}

@include bp.below("sm") {
  .ddd__grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
