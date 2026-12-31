<!--
  指标对比块（#1969 / design §10.3）：服务端下发 blocks，前端只有一套渲染器。
  - table：行 = 指标、列 = 标的；逐行读服务端 verdict（优 / 接近），不重抄方向表；
  - matrix：两两矩阵（重仓重叠等）；
  - 缺数一律「—」，不补 0；块级 caveats 收在 SectionHeader(info) 与块尾小注。

  §10.3 起：
  - 所有表统一 colgroup（首列固定、其余等分），不同块的同名列上下对齐；
  - 窄屏横向滚动时首列 sticky；
  - 数值与单位拆开渲染（单位小一号、可换行），长文本自然折行；
  - 事实行可带 links（如经理代表作 → 基金详情，新标签页打开）；
  - 经理列表头在姓名下以小字展示代表作名。
-->
<template>
  <CardBlock class="compare-page__section">
    <SectionHeader :title="block.title" :info="blockHint(block)" />
    <div v-if="block.layout === 'matrix'" class="compare-scrollx">
      <table class="detail-table detail-table--fixed compare-matrix">
        <colgroup>
          <col class="compare-col--label" />
          <col v-for="label in block.labels || []" :key="`c-${label}`" />
        </colgroup>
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
              :style="heatStyle(cell)"
            >
              {{ cell == null ? "—" : formatCompareValue(cell, "%") }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else class="compare-scrollx">
      <table class="detail-table detail-table--fixed compare-table">
        <colgroup>
          <col class="compare-col--label" />
          <col v-for="col in columns" :key="col.key" />
        </colgroup>
        <!-- 列名不进表格：§10.3 方案 A 由页级吸顶条统一展示，避免每张表重复一遍；
             保留 thead 仅供读屏（视觉隐藏），列关联语义不丢。 -->
        <thead class="compare-table__head">
          <tr>
            <th scope="col">指标</th>
            <th
              v-for="col in columns"
              :key="col.key"
              scope="col"
              class="detail-table__num compare-col__head"
            >
              <span class="compare-col__name">{{ col.name }}</span>
              <span v-if="col.representative_name" class="compare-col__rep">
                {{ col.representative_name }}
              </span>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in block.rows || []" :key="row.key">
            <th scope="row">
              {{ row.label }}
              <span
                v-if="block.compare_on === 'percentile'"
                class="compare-row__basis"
              >
                同类分位
              </span>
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
              <!-- 「准备中」缺数格（#4305）：pending 列的 null 先骨架、超时降级为提示语；
                   非 pending 列的 null 是「确实没有」，照常显「—」 -->
              <span
                v-if="isPendingCell(i, value, pendingIndices)"
                class="compare-cell__pending"
                :class="{ 'is-timed-out': timedOut }"
                :aria-label="timedOut ? '数据准备中' : '骨架屏'"
              >
                {{ timedOut ? "准备中" : "" }}
              </span>
              <CompareCell
                v-else
                :value="value"
                :unit="row.unit"
                :verdict="verdictOf(row, i)"
                :link="linkOf(row, i)"
                :part="cellPartOf(row, i)"
                :reference="referenceOf(row, i)"
                :percentile="block.compare_on === 'percentile'"
              />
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
  CompareCellPart,
  CompareColumn,
  CompareLink,
  CompareTableRow
} from "@/api/products/compare";
import {
  blockHint,
  formatCompareValue,
  heatStyle,
  isPendingCell,
  verdictOf
} from "../compareModel";
import CompareCell from "./CompareCell.vue";

defineOptions({ name: "CompareBlockCard" });

defineProps<{
  block: CompareBlock;
  columns: CompareColumn[];
  /** 本轮「准备中」的列下标（#4305）：这些列的 null 格显示骨架/提示，非 pending 列照常「—」 */
  pendingIndices?: number[];
  /** 骨架屏是否已超时降级（8s）：true 时缺数格显示「准备中」文案，轮询继续 */
  timedOut?: boolean;
}>();

function linkOf(row: CompareTableRow, index: number): CompareLink | null {
  return row.links?.[index] ?? null;
}

function cellPartOf(
  row: CompareTableRow,
  index: number
): CompareCellPart | null {
  return row.cell_parts?.[index] ?? null;
}

function referenceOf(row: CompareTableRow, index: number): string | null {
  return row.reference_values?.[index] ?? null;
}
</script>

<style scoped>
.compare-page__section {
  margin-bottom: var(--space-compact);
}

.compare-scrollx {
  overflow-x: auto;
}

/* 列宽：首列与吸顶条共用 --compare-label-col（定义于 compare-page.scss），
   其余等分（table-layout: fixed 下同名列上下对齐） */
.compare-table,
.compare-matrix {
  table-layout: fixed;
}

.compare-col--label {
  width: var(--compare-label-col, 160px);
}

.compare-row__basis {
  display: inline-block;
  padding: 0 5px;
  margin-left: var(--space-1);
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--brand-ink);
  background-color: var(--brand-100);
  border-radius: var(--radius-pill);
}

.compare-table th,
.compare-table td,
.compare-matrix th,
.compare-matrix td {
  padding-top: var(--space-2);
  padding-bottom: var(--space-2);
  line-height: 1.5;
  overflow-wrap: anywhere;
  white-space: normal;
}

/* 视觉隐藏但保留表格语义：列名由页级吸顶条展示（§10.3 方案 A） */
.compare-table__head {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  white-space: nowrap;
  border: 0;
  clip: rect(0 0 0 0);
}

.compare-col__head {
  vertical-align: top;
}

.compare-col__name {
  display: block;
  font-weight: 500;
  color: var(--text-primary);
}

.compare-col__rep {
  display: block;
  margin-top: 2px;
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-tertiary-ink);
}

/* 窄屏横向滚动：首列（指标名）sticky，背景不透明以遮住滚过内容 */
.compare-table th[scope="row"],
.compare-matrix th[scope="row"] {
  position: sticky; /* sticky-table-allow: 仅首列横向吸附，非表头吸顶；本表无固定高度/内部纵向滚动 */
  left: 0;
  z-index: 1;
  background-color: var(--bg-card);
}

.compare-table .is-best {
  font-weight: 600;
  color: var(--color-rise-ink);
}

.compare-table .is-close {
  color: var(--text-primary);
}

.compare-page__caveats {
  margin-top: var(--space-compact);
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.compare-page__caveats p {
  margin: 0;
}

/* 「准备中」缺数格（#4305）：pending 列的 null 格先骨架后文案，非 pending 的 null 照常「—」 */
.compare-cell__pending {
  display: inline-block;
  min-width: 48px;
  height: 14px;
  border-radius: var(--radius-pill);
  background-color: var(--bg-soft);
  animation: compare-cell-pulse 1.2s ease-in-out infinite;
}

.compare-cell__pending.is-timed-out {
  min-width: 0;
  height: auto;
  background: none;
  animation: none;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

@keyframes compare-cell-pulse {
  0%,
  100% {
    opacity: 1;
  }

  50% {
    opacity: 0.4;
  }
}
</style>
