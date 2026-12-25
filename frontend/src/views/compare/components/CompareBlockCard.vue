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
              <RouterLink
                v-if="linkOf(row, i)"
                class="compare-link"
                :to="linkTo(linkOf(row, i)!)"
                target="_blank"
                rel="noopener"
              >
                {{ valueText(value) }}
                <span
                  v-if="valueUnit(value, row.unit)"
                  class="compare-value__unit"
                >
                  {{ valueUnit(value, row.unit) }}
                </span>
              </RouterLink>
              <template v-else>
                {{ valueText(value)
                }}<span
                  v-if="valueUnit(value, row.unit)"
                  class="compare-value__unit"
                >
                  {{ valueUnit(value, row.unit) }}
                </span>
              </template>
              <span v-if="verdictOf(row, i) === 'best'" class="compare-verdict">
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
import { RouterLink } from "vue-router";
import BasisTip from "@/components/BasisTip/index.vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type {
  CompareBlock,
  CompareColumn,
  CompareLink,
  CompareTableRow
} from "@/api/products/compare";
import { productRoute } from "@/utils/productIdentity";
import {
  blockHint,
  formatCompareValue,
  heatStyle,
  valueText,
  valueUnit,
  verdictOf
} from "../compareModel";

defineOptions({ name: "CompareBlockCard" });

defineProps<{
  block: CompareBlock;
  columns: CompareColumn[];
}>();

/** 该列是否有内链（无则走纯文本分支） */
function linkOf(row: CompareTableRow, index: number): CompareLink | null {
  return row.links?.[index] ?? null;
}

function linkTo(link: CompareLink) {
  return productRoute({ assetType: link.asset_type, symbol: link.symbol });
}
</script>

<style scoped>
.compare-page__section {
  margin-bottom: var(--space-compact);
}

.compare-scrollx {
  overflow-x: auto;
}

/* 列宽：首列 26%，其余等分（table-layout: fixed 下同名列上下对齐） */
.compare-col--label {
  width: 26%;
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

/* 单位小一号、可换行：净值 4.8124% 这类长值在窄列里不撑破单元格 */
.compare-value__unit {
  margin-left: 1px;
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-tertiary-ink);
  white-space: nowrap;
}

.compare-link {
  color: var(--brand-ink);
  text-decoration: none;
}

.compare-link:hover {
  text-decoration: underline;
}

.compare-link:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}

.compare-verdict {
  display: inline-block;
  padding: 0 5px;
  margin-left: var(--space-1);
  font-size: var(--text-label);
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
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.compare-page__caveats p {
  margin: 0;
}
</style>
