<!--
  基金经理研究报告 LM 判断层渲染块（#4148，契约 §3/§6）。

  只渲染经后端 QC 通过的叙事：QC 不过时后端返回 `narrative: null`，本组件不渲染，
  报告页自动降级回确定性事实层，不半渲染。公开态 / 私人决策卡的裁剪由后端
  `strip_for_audience` 唯一出口完成，前端不再自行过滤代表作。
-->
<template>
  <div
    v-if="narrative && (sectionId ? sectionText : narrative.summary)"
    class="mn"
  >
    <p class="mn__badge">{{ label }}</p>

    <template v-if="sectionId">
      <p class="mn__text">{{ sectionText?.text }}</p>
    </template>
    <template v-else>
      <p class="mn__text">{{ narrative.summary.text }}</p>

      <div v-if="narrative.positioning?.length" class="mn__group">
        <h3 class="mn__h3">分层定位</h3>
        <div
          v-for="item in narrative.positioning"
          :key="item.key"
          class="mn__card"
        >
          <p class="mn__label">{{ item.label }}</p>
          <p class="mn__line">适配：{{ item.fit_for }}</p>
          <p class="mn__line">不适配：{{ item.not_fit_for }}</p>
        </div>
      </div>

      <div v-if="narrative.falsifiable_conditions?.length" class="mn__group">
        <h3 class="mn__h3">什么情况下这个判断会作废</h3>
        <div
          v-for="item in narrative.falsifiable_conditions"
          :key="item.key"
          class="mn__card"
        >
          <p class="mn__line">触发：{{ item.condition }}</p>
          <p class="mn__line">作废：{{ item.invalidates }}</p>
        </div>
      </div>

      <div
        v-if="narrative.representative_products?.by_direction?.length"
        class="mn__group"
      >
        <h3 class="mn__h3">按仓位定位的代表产品</h3>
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

.mn__line {
  margin: var(--space-1) 0;
  line-height: 1.65;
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
