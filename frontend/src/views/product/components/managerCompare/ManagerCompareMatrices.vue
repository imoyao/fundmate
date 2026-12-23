<!--
  经理对比的两张矩阵（#1945）：指标矩阵 + 资历与规模矩阵。

  为什么是「指标为行、经理为列」而不是每人一张卡：
  并排对比要回答的是「同一项上几位差多少」，行=指标才有同一把尺子；换成每人一张卡，
  读者得自己在三张卡之间来回找同一个字段名。数字列走 `.detail-table__num`（详情页
  表格唯一约定），缺数一律「—」，不补 0。
-->
<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import {
  columnFacts,
  compareMetricRows,
  percentileText
} from "./managerCompareModel";
import type {
  ManagerCompareColumn,
  ManagerCompareResult
} from "@/api/products/managerCompare";

defineOptions({ name: "ManagerCompareMatrices" });

const props = defineProps<{
  managers: ManagerCompareColumn[];
  directions: ManagerCompareResult["metric_directions"];
  basis: ManagerCompareResult["comparison_basis"];
}>();

const metricRows = computed(() =>
  compareMetricRows(props.managers, props.directions)
);

const factsRows = computed(() =>
  props.managers.map(column => columnFacts(column))
);

const BASIS_NOTE =
  "同一类型可直接比绝对值；跨类型只比同类分位（分位已归一为越大越好）。方向标注说明该指标数值越大是好还是差。";
</script>

<template>
  <div class="mc-matrices">
    <p class="mc-matrices__basis">
      {{
        props.basis === "absolute"
          ? "同一类型 · 可直接比绝对值"
          : "跨类型 · 只比同类分位，不比绝对值"
      }}
      <BasisTip :text="BASIS_NOTE" aria-label="对比口径说明" />
    </p>

    <section class="mc-matrices__section">
      <h4 class="mc-matrices__title">业绩与风险（代表作）</h4>
      <!-- table-col-allow: 指标名 + 每位经理一列（≤4），列数由人数决定 -->
      <div class="mc-matrices__scroll">
        <table class="detail-table detail-table--fixed">
          <thead>
            <tr>
              <th>指标</th>
              <th
                v-for="manager in props.managers"
                :key="manager.mgr_code"
                class="detail-table__num"
              >
                {{ manager.name }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in metricRows" :key="row.key">
              <th scope="row" class="mc-matrices__label">
                {{ row.label }}
                <span class="mc-matrices__direction">{{
                  row.higherBetter ? "越高越好" : "越低越好"
                }}</span>
              </th>
              <td
                v-for="(cell, index) in row.cells"
                :key="index"
                class="detail-table__num"
              >
                {{ cell }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="mc-matrices__section">
      <h4 class="mc-matrices__title">同类分位</h4>
      <div class="mc-matrices__scroll">
        <table class="detail-table detail-table--fixed">
          <thead>
            <tr>
              <th>指标</th>
              <th
                v-for="manager in props.managers"
                :key="manager.mgr_code"
                class="detail-table__num"
              >
                {{ manager.name }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in metricRows" :key="`pct-${row.key}`">
              <th scope="row" class="mc-matrices__label">{{ row.label }}</th>
              <td
                v-for="(manager, index) in props.managers"
                :key="index"
                class="detail-table__num"
              >
                {{ percentileText(manager.peer_percentiles?.[row.key]) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="mc-matrices__section">
      <h4 class="mc-matrices__title">管理规模与资历</h4>
      <div class="mc-matrices__scroll">
        <table class="detail-table detail-table--fixed">
          <thead>
            <tr>
              <th>项</th>
              <th
                v-for="manager in props.managers"
                :key="manager.mgr_code"
                class="detail-table__num"
              >
                {{ manager.name }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row" class="mc-matrices__label">从业年限</th>
              <td
                v-for="(facts, index) in factsRows"
                :key="index"
                class="detail-table__num"
              >
                {{ facts.tenureText }}
              </td>
            </tr>
            <tr>
              <th scope="row" class="mc-matrices__label">在管规模</th>
              <td
                v-for="(facts, index) in factsRows"
                :key="index"
                class="detail-table__num"
              >
                {{ facts.scaleText }}
              </td>
            </tr>
            <tr>
              <th scope="row" class="mc-matrices__label">任职基金</th>
              <td
                v-for="(facts, index) in factsRows"
                :key="index"
                class="detail-table__num"
              >
                {{ facts.fundCountText }}
              </td>
            </tr>
            <tr>
              <th scope="row" class="mc-matrices__label">最佳回报</th>
              <td
                v-for="(facts, index) in factsRows"
                :key="index"
                class="detail-table__num"
              >
                {{ facts.bestReturnText }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style lang="scss" scoped>
.mc-matrices {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.mc-matrices__basis {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.mc-matrices__title {
  margin: 0 0 var(--space-2);
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.mc-matrices__scroll {
  overflow-x: auto;
}

.mc-matrices__label {
  font-size: var(--text-label);
  white-space: nowrap;
}

.mc-matrices__direction {
  margin-left: var(--space-1);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
