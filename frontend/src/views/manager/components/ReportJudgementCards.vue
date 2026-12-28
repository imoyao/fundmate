<!--
  分项判断卡片（#4167，design.md §4.3 / §5.3）：结论标签 + 为什么配 +
  为什么不多配 + 何时调整 + 刻度。所有字段来自事实层判据与 QC 叙事，
  不臆造产品推荐；观点地图悬停对应卡片时 .is-sel 联动。
-->
<template>
  <div class="rjc">
    <div
      v-for="card in cards"
      :key="card.key"
      :class="['rjc__card', { 'is-sel': selectedKey === card.key }]"
      :data-a="card.key"
    >
      <div class="rjc__hd">
        <span class="rjc__sw" :style="{ background: card.color }" />
        <b>{{ card.name }}</b>
        <span class="rjc__tag" :class="card.tagClass">{{ card.tag }}</span>
      </div>
      <div class="rjc__meter">
        <div class="rjc__track" />
        <div
          class="rjc__dot"
          :style="{ left: `${(card.pos / 4) * 100}%`, background: card.color }"
        />
        <div class="rjc__lab">
          <span>不满足</span><span>待观察</span><span>满足</span>
        </div>
      </div>
      <div class="rjc__pc">
        <div class="rjc__pro"><em>为什么配</em>{{ card.pro }}</div>
        <div class="rjc__con"><em>为什么不多配</em>{{ card.con }}</div>
      </div>
      <div class="rjc__chg"><b>何时调整：</b>{{ card.chg }}</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type {
  ManagerConclusionRule,
  ManagerNarrativePayload
} from "@/api/products";

defineOptions({ name: "ReportJudgementCards" });

const props = defineProps<{
  rules: ManagerConclusionRule[];
  narrative: ManagerNarrativePayload | null;
  coverageNote?: string;
  selectedKey?: string;
}>();

const COLORS = [
  "var(--brand-600)",
  "var(--color-info)",
  "var(--chart-03)",
  "var(--chart-04)"
];

const cards = computed(() =>
  props.rules.map((rule, index) => {
    const passed = Boolean(rule.available && rule.passed);
    const tag = !rule.available ? "缺数据" : passed ? "满足" : "未满足";
    const dimension = props.narrative?.dimension_judgements?.[index];
    const falsifiable = props.narrative?.falsifiable_conditions?.[index];
    return {
      key: rule.key,
      name: rule.label,
      color: COLORS[index % COLORS.length],
      tag,
      tagClass: !rule.available ? "is-na" : passed ? "is-ow" : "is-uw",
      pos: !rule.available ? 2 : passed ? 3.6 : 0.8,
      pro:
        dimension?.why_include?.text ||
        [rule.criterion, rule.observed || rule.reason]
          .filter(Boolean)
          .join("；实测："),
      con:
        dimension?.why_limit?.text ||
        rule.reason ||
        props.coverageNote ||
        "判据未满足或数据覆盖不足，不能据此推断超额可持续。",
      chg:
        dimension?.when_adjust?.text ||
        falsifiable?.condition ||
        (passed
          ? "跌破该判据的阈值即重新复核"
          : "补齐全量数据或达到阈值后再复核")
    };
  })
);
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.rjc {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
}

.rjc__card {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-top: 3px solid var(--brand-600);
  border-radius: var(--radius-xs);
}

.rjc__card.is-sel {
  box-shadow: 0 0 0 2px var(--brand-600) inset;
}

.rjc__hd {
  display: flex;
  gap: var(--space-2);
  align-items: center;
}

.rjc__hd b {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.rjc__tag {
  padding: 0 6px;
  margin-left: auto;
  font-size: var(--text-label);
  border-radius: var(--radius-xs);
}

.rjc__tag.is-ow {
  color: var(--color-rise-ink);
  background: var(--brand-100);
}

.rjc__tag.is-uw {
  color: var(--color-fall-ink);
  background: var(--bg-muted);
}

.rjc__tag.is-na {
  color: var(--text-tertiary-ink);
  background: var(--bg-muted);
}

.rjc__sw {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 2px;
}

.rjc__meter {
  position: relative;
  height: 34px;
}

.rjc__track {
  position: absolute;
  top: 6px;
  right: 0;
  left: 0;
  height: 6px;
  background: linear-gradient(
    90deg,
    var(--color-fall-ink),
    var(--bg-muted) 50%,
    var(--color-rise-ink)
  );
  border-radius: 3px;
  opacity: 0.4;
}

.rjc__dot {
  position: absolute;
  top: 0;
  width: 16px;
  height: 16px;
  margin-left: -8px;
  border: 3px solid var(--bg-card);
  border-radius: 50%;
}

.rjc__lab {
  display: flex;
  justify-content: space-between;
  margin-top: 18px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.rjc__pc {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-2);
  font-size: var(--text-label);
  line-height: 1.6;
}

.rjc__pc > div {
  padding: var(--space-2);
  border-radius: var(--radius-xs);
}

.rjc__pro {
  background: var(--brand-100);
}

.rjc__con {
  background: var(--bg-muted);
}

.rjc__pc em {
  display: block;
  margin-bottom: 2px;
  font-style: normal;
  font-weight: 600;
  color: var(--text-primary);
}

.rjc__chg {
  padding-top: var(--space-2);
  font-size: var(--text-label);
  color: var(--text-secondary);
  border-top: 1px dashed var(--border-light);
}

.rjc__chg b {
  color: var(--text-primary);
}

@include bp.below("md") {
  .rjc,
  .rjc__pc {
    grid-template-columns: 1fr;
  }
}
</style>
