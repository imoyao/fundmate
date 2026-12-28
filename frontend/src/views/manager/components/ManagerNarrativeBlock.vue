<!--
  基金经理研究报告 LM 判断层渲染块（#4148 / 契约 v2 #4166）。

  只渲染经后端 QC 通过的叙事：QC 不过时后端返回 `narrative: null`，本组件不渲染，
  报告页自动降级回确定性事实层，不半渲染。公开态 / 私人决策卡的裁剪由后端
  `strip_for_audience` 唯一出口完成，前端不再自行过滤代表作。
-->
<template>
  <div v-if="visible" class="mn">
    <p class="mn__badge">{{ label }}</p>

    <template v-if="sectionId">
      <p class="mn__text">{{ sectionText?.text }}</p>
    </template>
    <template v-else>
      <div class="mn__group">
        <h3 class="mn__h3">我的思路</h3>
        <p class="mn__text">{{ narrative.thesis.text }}</p>
      </div>

      <div class="mn__group">
        <h3 class="mn__h3">总判断</h3>
        <div class="mn__card">
          <p class="mn__label">经理能力层</p>
          <p class="mn__line">{{ narrative.verdict.manager_ability.text }}</p>
        </div>
        <div class="mn__card">
          <p class="mn__label">当下买点层</p>
          <p class="mn__line">{{ narrative.verdict.entry_timing.text }}</p>
        </div>
        <p class="mn__text">{{ narrative.verdict.overall.text }}</p>
      </div>

      <div class="mn__group">
        <h3 class="mn__h3">怎么做</h3>
        <div class="mn__card">
          <p class="mn__label">首选方向</p>
          <p class="mn__line">
            {{ narrative.approach.primary_direction.text }}
          </p>
        </div>
        <div class="mn__card">
          <p class="mn__label">节奏</p>
          <p class="mn__line">{{ narrative.approach.rhythm.text }}</p>
        </div>
      </div>

      <div class="mn__group">
        <h3 class="mn__h3">期待</h3>
        <div class="mn__card">
          <p class="mn__label">收益区间</p>
          <p class="mn__line">{{ narrative.expectation.return_range.text }}</p>
        </div>
        <div class="mn__card">
          <p class="mn__label">风险区间</p>
          <p class="mn__line">{{ narrative.expectation.risk_range.text }}</p>
        </div>
      </div>

      <div v-if="narrative.dimension_judgements.length" class="mn__group">
        <h3 class="mn__h3">分项判断</h3>
        <div
          v-for="item in narrative.dimension_judgements"
          :key="item.key"
          class="mn__card"
        >
          <p class="mn__label">
            {{ item.label }}
            <span class="mn__scale">{{ SCALE_LABELS[item.scale] }}</span>
          </p>
          <p class="mn__line">为什么配：{{ item.why_include.text }}</p>
          <p class="mn__line">为什么不多配：{{ item.why_limit.text }}</p>
          <p class="mn__line">何时调整：{{ item.when_adjust.text }}</p>
        </div>
      </div>

      <div v-if="narrative.falsifiable_conditions.length" class="mn__group">
        <h3 class="mn__h3">何时改判</h3>
        <div
          v-for="item in narrative.falsifiable_conditions"
          :key="item.key"
          class="mn__card"
        >
          <p class="mn__line">触发：{{ item.condition }}</p>
          <p class="mn__line">作废：{{ item.invalidates }}</p>
        </div>
      </div>

      <div v-if="narrative.key_numbers.length" class="mn__group">
        <h3 class="mn__h3">关键数字</h3>
        <ul class="mn__numbers">
          <li v-for="(item, index) in narrative.key_numbers" :key="index">
            {{ item.label }}：{{ item.value }}
          </li>
        </ul>
      </div>

      <div
        v-if="narrative.representative_products?.by_direction?.length"
        class="mn__group"
      >
        <h3 class="mn__h3">按分项判断的代表产品</h3>
        <div
          v-for="item in narrative.representative_products.by_direction"
          :key="item.direction"
          class="mn__card"
        >
          <p class="mn__line">
            主推
            <FundRef
              :code="item.primary.fund_code"
              :name="fundNames?.[item.primary.fund_code]"
            />：{{ item.primary.reason }}
          </p>
          <p v-if="item.backup" class="mn__line">
            备选
            <FundRef
              :code="item.backup.fund_code"
              :name="fundNames?.[item.backup.fund_code]"
            />：{{ item.backup.reason }}
          </p>
        </div>
        <p
          v-if="narrative.representative_products.excluded?.length"
          class="mn__cap"
        >
          未纳入：
          <template
            v-for="(x, i) in narrative.representative_products.excluded"
            :key="x.fund_code"
          >
            <span v-if="i > 0">；</span>
            <FundRef :code="x.fund_code" :name="fundNames?.[x.fund_code]" />：{{
              x.reason
            }}
          </template>
        </p>
      </div>

      <ul v-if="narrative.caveats?.length" class="mn__caveats">
        <li v-for="(item, index) in narrative.caveats" :key="index">
          {{ item }}
        </li>
      </ul>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { ManagerNarrativePayload } from "@/api/products";
import FundRef from "./FundRef.vue";

defineOptions({ name: "ManagerNarrativeBlock" });

const SCALE_LABELS: Record<string, string> = {
  core: "核心仓",
  satellite: "卫星仓",
  watch: "观察仓"
};

const props = defineProps<{
  narrative: ManagerNarrativePayload | null;
  sectionId?: string;
  label: string;
  /** 基金代码 → 名称，用于把代表产品渲染成「名称（编码）」并可点内链 */
  fundNames?: Record<string, string>;
}>();

const sectionText = computed(() =>
  props.sectionId
    ? props.narrative?.sections?.find(item => item.id === props.sectionId) ||
      null
    : null
);

const visible = computed(() =>
  Boolean(
    props.narrative &&
    (props.sectionId ? sectionText.value : props.narrative.verdict)
  )
);
</script>

<style scoped lang="scss">
.mn {
  padding: var(--space-4) var(--space-5);
  margin: var(--space-4) 0;
  background: var(--brand-100);
  border-left: 3px solid var(--brand-700);
  border-radius: var(--radius-md);
}

.mn__badge {
  margin: 0 0 var(--space-2);
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--brand-700);
}

.mn__text {
  margin: 0;
  font-size: var(--text-body);
  line-height: 1.75;
  color: var(--text-primary);
}

.mn__group {
  margin-top: var(--space-4);
}

.mn__h3 {
  margin: 0 0 var(--space-2);
  font-size: var(--text-body);
  color: var(--text-title);
}

.mn__card {
  padding: var(--space-3) var(--space-4);
  margin-bottom: var(--space-2);
  background: var(--bg-page);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-xs);
}

.mn__label {
  margin: 0 0 var(--space-1);
  font-weight: 600;
  color: var(--brand-700);
}

.mn__scale {
  padding: 0 6px;
  margin-left: var(--space-2);
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-tertiary-ink);
  background: var(--bg-muted);
  border-radius: var(--radius-xs);
}

.mn__line {
  margin: var(--space-1) 0;
  line-height: 1.65;
  color: var(--text-body);
}

.mn__numbers {
  padding-left: var(--space-5);
  margin: var(--space-1) 0 0;
  line-height: 1.75;
  color: var(--text-body);
}

.mn__cap,
.mn__caveats {
  margin: var(--space-2) 0 0;
  font-size: var(--text-small);
  line-height: 1.65;
  color: var(--text-tertiary-ink);
}

.mn__caveats {
  padding-left: var(--space-5);
}
</style>
