<!--
  OverviewFactsGrid · 概览卡事实区（2027-01 首屏重构）

  - 纯文字 3 列网格（label 在上 / 值在下），**不套底色块、不加圆角与边框**：
    卡片内只保留一层边界，与上方指标带靠字号、留白和分隔线分层；
  - 恰好 4 项时降为 2×2，避免 3+1 的孤儿行；
  - 缺失的事实由模型直接不产出（不渲染一排「—」）；
  - 股票 / ETF 的「申万行业」由父级命名插槽 `#marketContext` 注入（沿用
    `ProductMarketContextSection compact`，不重复取数）。
-->
<script setup lang="ts">
import { computed, useSlots } from "vue";
import type { OverviewFact, OverviewMeta } from "../productOverviewModel";

const props = defineProps<{
  facts: OverviewFact[];
  meta?: OverviewMeta[];
}>();

const slots = useSlots();
/** 事实格 + 插槽格合计恰好 4 格 → 2×2，其余按 3 列 */
const factCount = computed(
  () => props.facts.length + (slots.marketContext ? 1 : 0)
);
</script>

<template>
  <div v-if="factCount || meta?.length" class="ov-body">
    <dl
      v-if="factCount"
      class="ov-facts"
      :class="{ 'ov-facts--pair': factCount === 4 }"
      aria-label="产品事实"
    >
      <div
        v-for="fact in facts"
        :key="fact.key"
        class="ov-fact"
        :data-fact="fact.key"
      >
        <dt class="ov-fact__label">{{ fact.label }}</dt>
        <dd class="ov-fact__value" :title="fact.title">
          <template v-if="fact.links?.length">
            <template v-for="(link, i) in fact.links" :key="link.to">
              <span v-if="i > 0" aria-hidden="true">、</span>
              <RouterLink class="ov-fact__link" :to="link.to">{{
                link.name
              }}</RouterLink>
            </template>
          </template>
          <template v-else>
            <span>{{ fact.value }}</span>
            <span v-if="fact.note" class="ov-fact__note">{{ fact.note }}</span>
          </template>
        </dd>
      </div>

      <div v-if="$slots.marketContext" class="ov-fact" data-fact="market">
        <dt class="ov-fact__label">申万行业</dt>
        <dd class="ov-fact__value">
          <slot name="marketContext" />
        </dd>
      </div>
    </dl>

    <dl v-if="meta?.length" class="ov-meta" aria-label="产品附注">
      <template v-for="(item, i) in meta" :key="item.key">
        <span v-if="i > 0" class="ov-meta__sep" aria-hidden="true" />
        <div class="ov-meta__item">
          <dt class="ov-meta__k">{{ item.label }}</dt>
          <dd class="ov-meta__v" :title="item.title">{{ item.value }}</dd>
        </div>
      </template>
    </dl>
  </div>
</template>

<style scoped>
@use "@/style/breakpoints" as bp;

.ov-body {
  padding: 18px var(--space-standard) 16px;
}

.ov-facts {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px var(--space-loose);
  margin: 0;
}

.ov-facts--pair {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.ov-fact {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.ov-fact__label {
  font-size: var(--text-label);
  line-height: 1.4;
  color: var(--text-tertiary-ink);
  white-space: nowrap;
}

.ov-fact__value {
  display: flex;
  gap: 6px;
  align-items: baseline;
  min-width: 0;
  margin: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-small);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  line-height: 1.45;
  color: var(--text-primary);
  white-space: nowrap;
}

.ov-fact__note {
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-tertiary-ink);
}

.ov-fact__link {
  color: var(--brand-ink);
  text-decoration: none;
  text-underline-offset: 2px;
}

.ov-fact__link:hover {
  text-decoration: underline;
}

.ov-fact__link:focus-visible {
  outline: 2px solid var(--brand-700);
  outline-offset: 2px;
}

.ov-meta {
  display: flex;
  gap: 0;
  align-items: center;
  min-width: 0;
  margin: 12px 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.ov-meta__item {
  display: inline-flex;
  gap: 6px;
  align-items: baseline;
  min-width: 0;
}

.ov-meta__k {
  flex: none;
}

.ov-meta__v {
  min-width: 0;
  margin: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text-secondary);
  white-space: nowrap;
}

.ov-meta__sep {
  flex: none;
  width: 1px;
  height: 11px;
  margin: 0 var(--space-3);
  background: var(--border-default);
}

@include bp.below("lg") {
  .ov-facts,
  .ov-facts--pair {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .ov-meta {
    flex-direction: column;
    gap: 4px;
    align-items: flex-start;
  }

  .ov-meta__sep {
    display: none;
  }
}

@include bp.below("sm") {
  .ov-body {
    padding: 14px var(--space-compact) 12px;
  }

  .ov-facts,
  .ov-facts--pair {
    gap: 12px var(--space-compact);
  }

  .ov-meta__v {
    white-space: normal;
  }
}
</style>
