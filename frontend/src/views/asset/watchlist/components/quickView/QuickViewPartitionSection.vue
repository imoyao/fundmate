<script setup lang="ts">
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import type { Partition } from "./partitionFacts";

/**
 * 品类信息分区：按 asset_type 给二到四组键值，统一走抽屉骨架的
 * `.pd-partition` + `.pd-facts`（无描边、无卡片套卡片）。
 * 分区本身不含业务逻辑，取值与空值口径在 `partitionFacts.ts`。
 */
defineProps<{ partition: Partition }>();
</script>

<template>
  <DrawerSection :title="partition.title">
    <div class="pd-partition">
      <dl class="pd-facts">
        <div v-for="fact in partition.facts" :key="fact.label" class="pd-fact">
          <dt class="pd-fact__label">{{ fact.label }}</dt>
          <dd
            class="pd-fact__value"
            :class="{
              'pd-fact__value--rise': fact.tone === 'rise',
              'pd-fact__value--fall': fact.tone === 'fall'
            }"
          >
            {{ fact.value }}
          </dd>
          <dd v-if="fact.note" class="pd-fact__note">{{ fact.note }}</dd>
        </div>
      </dl>
    </div>
  </DrawerSection>
</template>
