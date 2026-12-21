<script setup lang="ts">
import { computed } from "vue";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import type { ManagerProfileResult } from "@/api/products";

/**
 * 基金经理区块（2026-12-21，用户反馈「经理抽屉只显示公司、还显示了两遍」）。
 *
 * 用户原话：「应该把它的代表作基金也显示出来。现在只显示他所在的公司，而且显示了两遍……
 * 感觉没有必要，应该显示一些更有价值的信息，比如他的代表作或者他的什么年化之类的这些指标」。
 *
 * 所以本区块给的是**档案指标 + 代表作**，而不是再写一遍公司：
 * - 指标：从业年限 / 在管规模 / 最佳回报（后端 `*_display` 直接消费，前端不做 ÷365 换算）；
 * - 代表作：`funds[]` 里 `is_classic` 为真的那只（无标记时退回在任基金前几只）。
 *
 * 公司仍在「信息」分区里出现一次（`partitionFacts` 的经理分支），头部不再重复。
 */
const props = defineProps<{
  loading: boolean;
  profile: ManagerProfileResult | null;
}>();

const DASH = "—";

const metrics = computed(() => {
  const p = props.profile;
  if (!p) return [];
  return [
    { label: "从业年限", value: p.tenure_display?.text ?? DASH },
    { label: "在管规模", value: p.scale_display?.text ?? DASH },
    { label: "最佳回报", value: p.best_return_display?.text ?? DASH }
  ];
});

/** 代表作：优先 is_classic；没有标记时退回「在任」的基金（最多 3 只） */
const representativeFunds = computed(() => {
  const funds = props.profile?.funds ?? [];
  const classic = funds.filter(f => f.is_classic);
  if (classic.length) return classic.slice(0, 3);
  return funds.filter(f => f.is_active).slice(0, 3);
});
</script>

<template>
  <DrawerSection title="基金经理">
    <p v-if="loading" class="pd-hint">加载中…</p>
    <p v-else-if="!profile" class="pd-hint">暂无基金经理档案</p>
    <template v-else>
      <dl class="pd-facts">
        <div v-for="m in metrics" :key="m.label" class="pd-fact">
          <dt class="pd-fact__label">{{ m.label }}</dt>
          <dd class="pd-fact__value">{{ m.value }}</dd>
        </div>
      </dl>

      <div v-if="representativeFunds.length" class="wqv-mgr-funds">
        <span class="pd-partition__title">代表作</span>
        <ul class="wqv-mgr-funds__list">
          <li
            v-for="f in representativeFunds"
            :key="f.fund_code"
            class="wqv-li"
            :title="f.name"
          >
            <span class="wqv-li__name">{{ f.name }}</span>
            <span class="wqv-li__ratio">{{ f.fund_code }}</span>
          </li>
        </ul>
      </div>
    </template>
  </DrawerSection>
</template>

<style scoped lang="scss">
.wqv-mgr-funds {
  margin-top: var(--space-compact);
}

.wqv-mgr-funds__list {
  padding: 0;
  margin: var(--space-1) 0 0;
  list-style: none;
}

.wqv-li {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
  padding: 2px 0;
  font-size: var(--text-label);
}

.wqv-li__name {
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text-secondary);
  white-space: nowrap;
}

.wqv-li__ratio {
  flex-shrink: 0;
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}
</style>
