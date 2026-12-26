<script setup lang="ts">
import { ref } from "vue";
import { IconifyIconOffline } from "@/components/ReIcon";

/**
 * 「这条线怎么看」折叠科普（#1968）。
 *
 * 走势图的区间、口径、叠加层都已齐全，缺的是一句面向新手的读图说明。
 * 默认收起，与 `FundFeeGuide` 的「费率怎么读」同构；只解释口径，不重复图上的数字。
 */
const open = ref(false);
</script>

<template>
  <div class="trend-read">
    <button
      type="button"
      class="trend-read__head"
      :aria-expanded="open"
      aria-controls="trend-how-to-read"
      @click="open = !open"
    >
      <span>这条线怎么看</span>
      <span class="trend-read__action">
        {{ open ? "收起" : "展开" }}
        <IconifyIconOffline :icon="open ? 'ep:arrow-up' : 'ep:arrow-down'" />
      </span>
    </button>

    <div v-show="open" id="trend-how-to-read" class="trend-read__body">
      <p class="trend-read__item">
        场外基金默认画
        <strong>累计净值</strong
        >：已把历史分红加回去，比单位净值更适合看长期收益；分红后单位净值会变低，累计净值不会因此出现假下跌。
      </p>
      <p class="trend-read__item">
        切到
        <strong>业绩</strong>
        口径后，虚线是区间首日基准（0%）：曲线在虚线上方，说明这段时间累计为正收益。基准固定为区间首日，与「成立以来」的收益率不是同一个窗口。
      </p>
      <p class="trend-read__item">
        曲线和数字都来自历史净值，展示的是已经发生的事，不代表未来表现。
      </p>
    </div>
  </div>
</template>

<style scoped>
.trend-read {
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-light);
}

.trend-read__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: none;
  border: 0;
}

.trend-read__head:hover {
  color: var(--brand-ink);
}

.trend-read__head:focus-visible {
  color: var(--brand-800);
  outline: none;
  box-shadow: inset 0 0 0 2px var(--brand-700);
}

.trend-read__action {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  color: var(--brand-ink);
}

.trend-read__body {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding-top: var(--space-2);
}

.trend-read__item {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.trend-read__item strong {
  font-weight: 600;
  color: var(--text-primary);
}
</style>
