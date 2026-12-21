<script setup lang="ts">
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import type { KpiItem } from "./partitionFacts";

/**
 * 数字层级第二档（18/600）：每抽屉最多两格，只放「这个标的现在赚多少 / 值多少」，
 * 无持仓品类换成该品类最关键的两个数（转债溢价率与 YTM、指数市盈率与股息率、
 * 组合近半年收益与波动率）。空格不渲染，避免「重点位是空的」。
 */
defineProps<{
  title: string;
  items: KpiItem[];
}>();
</script>

<template>
  <DrawerSection v-if="items.length" :title="title">
    <dl class="pd-kpis">
      <div
        v-for="kpi in items"
        :key="kpi.label"
        class="pd-kpi wqv-cell"
        :data-tone="kpi.tone ?? 'neutral'"
      >
        <dt class="pd-kpi__label">{{ kpi.label }}</dt>
        <dd
          class="pd-kpi__value"
          :class="{
            'pd-kpi__value--rise': kpi.tone === 'rise',
            'pd-kpi__value--fall': kpi.tone === 'fall'
          }"
        >
          {{ kpi.value }}
        </dd>
        <dd v-if="kpi.sub" class="pd-kpi__sub">{{ kpi.sub }}</dd>
      </div>
    </dl>
  </DrawerSection>
</template>
