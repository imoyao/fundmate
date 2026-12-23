<!--
  经理级风格漂移（#1945）：代表作基金的月度主导风格序列摘要。

  只看**代表作基金**（口径与风格 DNA 同源同期）——在管基金加权需要「每只基金在总规模里
  的权重」，那份权重未落库；等权平均凑一个「经理级风格箱」等于造数字。
  序列形态不画折线（那条曲线在基金的「投资风格」区块已有），这里只给「主导风格有没有变过
  + 换过几次 + 起止时点」。
-->
<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import { driftSummary } from "./managerCompareModel";
import type { ManagerCompareColumn } from "@/api/products/managerCompare";

defineOptions({ name: "ManagerCompareDrift" });

const props = defineProps<{ managers: ManagerCompareColumn[] }>();

const rows = computed(() =>
  props.managers.map(manager => ({
    mgr_code: manager.mgr_code,
    name: manager.name,
    fund_code:
      manager.style_drift?.fund_code ?? manager.representative?.fund_code,
    summary: driftSummary(manager.style_drift ?? null)
  }))
);

const DRIFT_TIP =
  "取自代表作基金最近 5 年月度风格箱序列（主导风格 = 该时点暴露值最大的风格）；相邻时点主导风格不同记一次切换。";
</script>

<template>
  <section class="mc-drift">
    <h4 class="mc-drift__title">
      风格漂移
      <BasisTip :text="DRIFT_TIP" aria-label="风格漂移口径说明" />
    </h4>
    <ul class="mc-drift__list">
      <li v-for="row in rows" :key="row.mgr_code" class="mc-drift__row">
        <span class="mc-drift__name">{{ row.name }}</span>
        <template v-if="row.summary.available">
          <span class="mc-drift__headline">{{ row.summary.headline }}</span>
          <span class="mc-drift__detail">{{ row.summary.detail }}</span>
        </template>
        <span v-else class="mc-drift__detail">{{ row.summary.headline }}</span>
      </li>
    </ul>
  </section>
</template>

<style lang="scss" scoped>
.mc-drift {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.mc-drift__title {
  display: flex;
  gap: var(--space-1);
  align-items: center;
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.mc-drift__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}

.mc-drift__row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  align-items: baseline;
}

.mc-drift__name {
  min-width: 88px;
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-primary);
}

.mc-drift__headline {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.mc-drift__detail {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
