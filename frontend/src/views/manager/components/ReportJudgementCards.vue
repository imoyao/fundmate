<!--
  结论页四项判据卡（#4167，design.md §4.3 / §5.3）：每张卡只回答
  「这条判据是什么 / 实测到什么 / 是否满足」，叙事层按 key 对齐时补一句边界说明。
  只呈现可核验的实测与阈值，不套用四要素模板，也不拿覆盖率或通用套话填充，
  避免四张卡复读同一句废话。
-->
<template>
  <div class="rjc">
    <div
      v-for="card in cards"
      :key="card.key"
      class="rjc__card"
      :class="card.stateClass"
      :data-a="card.key"
    >
      <div class="rjc__hd">
        <span class="rjc__sw" :style="{ background: card.color }" />
        <b>{{ card.name }}</b>
        <span class="rjc__tag" :class="card.tagClass">{{ card.tag }}</span>
      </div>
      <dl class="rjc__facts">
        <dt>实测</dt>
        <dd class="rjc__obs" :class="card.obsClass">{{ card.observed }}</dd>
        <dt>判据</dt>
        <dd>{{ card.criterion }}</dd>
      </dl>
      <p v-if="card.boundary" class="rjc__extra">
        <b>边界：</b>{{ card.boundary }}
      </p>
      <p v-if="card.adjust" class="rjc__extra">
        <b>何时调整：</b>{{ card.adjust }}
      </p>
    </div>
    <p v-if="coverageNote" class="rjc__note">{{ coverageNote }}</p>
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
}>();

const COLORS = [
  "var(--brand-600)",
  "var(--color-info)",
  "var(--chart-03)",
  "var(--chart-04)"
];

const cards = computed(() => {
  const dims = new Map(
    (props.narrative?.dimension_judgements || []).map(item => [item.key, item])
  );
  return props.rules.map((rule, index) => {
    const dim = dims.get(rule.key);
    const passed = Boolean(rule.available && rule.passed);
    const tag = !rule.available ? "缺数据" : passed ? "满足" : "未满足";
    // 「数据缺席」与「实测未满足」视觉分层（2027-01-01 审计）：全红顶边把
    // 缺数据卡渲染得像负面判据；缺数据卡顶边与圆点转中性灰，满足/未满足不变。
    const stateClass = !rule.available ? "is-na" : passed ? "is-ow" : "is-uw";
    return {
      key: rule.key,
      name: rule.label,
      color: !rule.available
        ? "var(--border-default)"
        : COLORS[index % COLORS.length],
      tag,
      stateClass,
      tagClass: !rule.available ? "is-na" : passed ? "is-ow" : "is-uw",
      obsClass: !rule.available ? "is-na" : passed ? "is-pass" : "is-miss",
      observed: rule.observed || rule.reason || "—",
      criterion: rule.criterion,
      boundary: dim?.why_limit?.text || null,
      adjust: dim?.when_adjust?.text || null
    };
  });
});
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

/* 顶边色跟随判据状态：满足=品牌、未满足=信息蓝、缺数据=中性灰（is-na）。
   tag/obs 的 is-* 语义与这里共用同一组类名，规则见 computed stateClass。 */
.rjc__card.is-uw {
  border-top-color: var(--color-info);
}

.rjc__card.is-na {
  border-top-color: var(--border-light);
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

.rjc__sw {
  flex: none;
  width: 9px;
  height: 9px;
  border-radius: 50%;
}

.rjc__tag {
  padding: 0 6px;
  margin-left: auto;
  font-size: var(--text-label);
  font-weight: 600;
  border-radius: var(--radius-xs);
}

.rjc__tag.is-ow {
  color: var(--color-rise-ink);
  background: var(--brand-100);
}

.rjc__tag.is-uw {
  color: var(--color-info);
  background: var(--bg-muted);
}

.rjc__tag.is-na {
  color: var(--text-tertiary-ink);
  background: var(--bg-muted);
}

.rjc__facts {
  display: grid;
  grid-template-columns: 3em minmax(0, 1fr);
  gap: var(--space-1) var(--space-2);
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
}

.rjc__facts dt {
  color: var(--text-tertiary-ink);
}

.rjc__facts dd {
  margin: 0;
  color: var(--text-secondary);
}

.rjc__obs.is-pass {
  font-family: var(--font-number);
  font-weight: 600;
  color: var(--color-rise-ink);
}

.rjc__obs.is-miss {
  font-family: var(--font-number);
  font-weight: 600;
  color: var(--color-fall-ink);
}

.rjc__obs.is-na {
  color: var(--text-tertiary-ink);
}

.rjc__extra {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.rjc__note {
  grid-column: 1 / -1;
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

@include bp.below("md") {
  .rjc {
    grid-template-columns: 1fr;
  }
}
</style>
