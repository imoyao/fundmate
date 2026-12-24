<!--
  指标对比块（#1969）：服务端下发 blocks，前端只有一套渲染器。
  - table：行 = 指标、列 = 标的；逐行读服务端 verdict（优 / 接近），不重抄方向表；
  - matrix：两两矩阵（重仓重叠等）；
  - 缺数一律「—」，不补 0；块级 caveats 收在 SectionHeader(info) 与块尾小注。
-->
<template>
  <CardBlock class="compare-page__section">
    <SectionHeader :title="block.title" :info="blockHint(block)" />
    <div v-if="block.layout === 'matrix'" class="compare-scrollx">
      <table class="detail-table detail-table--fixed compare-matrix">
        <thead>
          <tr>
            <th scope="col">{{ block.title }}</th>
            <th
              v-for="(label, i) in block.labels || []"
              :key="i"
              scope="col"
              class="detail-table__num"
            >
              {{ label }}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(label, r) in block.labels || []" :key="r">
            <th scope="row">{{ label }}</th>
            <td
              v-for="(cell, c) in block.cells?.[r] || []"
              :key="c"
              class="detail-table__num"
            >
              {{ cell == null ? "—" : formatCompareValue(cell, "%") }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else class="compare-scrollx">
      <table class="detail-table detail-table--fixed compare-table">
        <thead>
          <tr>
            <th scope="col">指标</th>
            <th
              v-for="col in columns"
              :key="col.key"
              scope="col"
              class="detail-table__num"
            >
              {{ col.name }}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in block.rows || []" :key="row.key">
            <th scope="row">
              {{ row.label }}
              <BasisTip v-if="row.tip" :text="row.tip" />
            </th>
            <td
              v-for="(value, i) in row.values"
              :key="i"
              class="detail-table__num"
              :class="{
                'is-best': verdictOf(row, i) === 'best',
                'is-close': verdictOf(row, i) === 'close'
              }"
            >
              <span>{{ formatCompareValue(value, row.unit) }}</span>
              <span
                v-if="verdictOf(row, i) === 'best'"
                class="compare-verdict"
              >
                优
              </span>
              <span
                v-else-if="verdictOf(row, i) === 'close'"
                class="compare-verdict"
              >
                接近
              </span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="block.caveats?.length" class="compare-page__caveats">
      <p v-for="(caveat, i) in block.caveats" :key="i">{{ caveat }}</p>
    </div>
  </CardBlock>
</template>

<script setup lang="ts">
import BasisTip from "@/components/BasisTip/index.vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type {
  CompareBlock,
  CompareColumn
} from "@/api/products/compare";
import { blockHint, formatCompareValue, verdictOf } from "../compareModel";

defineOptions({ name: "CompareBlockCard" });

defineProps<{
  block: CompareBlock;
  columns: CompareColumn[];
}>();
</script>

<style scoped>
.compare-page__section {
  margin-bottom: var(--space-compact);
}

.compare-scrollx {
  overflow-x: auto;
}

.compare-table th,
.compare-table td,
.compare-matrix th,
.compare-matrix td {
  white-space: nowrap;
}

.compare-table .is-best {
  font-weight: 600;
  color: var(--color-rise-ink);
}

.compare-table .is-close {
  color: var(--text-primary);
}

.compare-verdict {
  display: inline-block;
  margin-left: var(--space-1);
  padding: 0 5px;
  font-size: 11px;
  font-weight: 400;
  border-radius: var(--radius-pill);
}

.is-best .compare-verdict {
  color: var(--color-rise-ink);
  background-color: var(--brand-100);
}

.is-close .compare-verdict {
  color: var(--text-tertiary-ink);
  background-color: var(--bg-subtle);
}

.compare-page__caveats {
  margin-top: var(--space-compact);
  color: var(--text-tertiary-ink);
  font-size: 12px;
  line-height: 1.6;
}

.compare-page__caveats p {
  margin: 0;
}
</style>
