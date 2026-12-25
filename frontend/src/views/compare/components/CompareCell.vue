<!--
  对比表单元格（2026-12-25 体验复盘）：一处收口三类呈现。
  1. cell_parts：持仓股票 / 现任经理，名称在上、占比在下，可点新标签页打开；
  2. 分位态：主行 = 同类分位（判优对象），次行「实际 …」= 指标绝对值仅作参考；
  3. 常规数值 / 事实行：数值与单位分离，逐项标「优 / 接近」。
-->
<template>
  <template v-if="part">
    <span v-if="part.items?.length" class="compare-cell__items">
      <template v-for="(item, j) in part.items" :key="j">
        <span v-if="j > 0" aria-hidden="true"> / </span>
        <RouterLink
          v-if="cellHref(item.link)"
          class="compare-link"
          :to="cellHref(item.link)!"
          target="_blank"
          rel="noopener noreferrer"
        >
          {{ item.label }}
        </RouterLink>
        <span v-else>{{ item.label }}</span>
      </template>
    </span>
    <template v-else>
      <RouterLink
        v-if="cellHref(part.link)"
        class="compare-link compare-cell__name"
        :to="cellHref(part.link)!"
        target="_blank"
        rel="noopener noreferrer"
      >
        {{ part.label || valueText(value) }}
      </RouterLink>
      <span v-else class="compare-cell__name">
        {{ part.label || valueText(value) }}
      </span>
      <span v-if="part.sub" class="compare-cell__sub">
        {{ part.sub }}
      </span>
    </template>
  </template>
  <template v-else-if="percentile && (value != null || reference)">
    <span class="compare-cell__main">
      {{ valueText(value)
      }}<span v-if="valueUnit(value, unit)" class="compare-value__unit">
        {{ valueUnit(value, unit) }}
      </span>
    </span>
    <span v-if="verdict === 'best'" class="compare-verdict is-best">优</span>
    <span v-else-if="verdict === 'close'" class="compare-verdict is-close"
      >接近</span
    >
    <span v-if="reference" class="compare-cell__sub">
      实际 {{ reference }}
    </span>
  </template>
  <template v-else>
    <RouterLink
      v-if="link"
      class="compare-link"
      :to="productRoute({ assetType: link.asset_type, symbol: link.symbol })"
      target="_blank"
      rel="noopener"
    >
      {{ valueText(value) }}
      <span v-if="valueUnit(value, unit)" class="compare-value__unit">
        {{ valueUnit(value, unit) }}
      </span>
    </RouterLink>
    <template v-else>
      {{ valueText(value)
      }}<span v-if="valueUnit(value, unit)" class="compare-value__unit">
        {{ valueUnit(value, unit) }}
      </span>
    </template>
    <span v-if="verdict === 'best'" class="compare-verdict is-best">优</span>
    <span v-else-if="verdict === 'close'" class="compare-verdict is-close"
      >接近</span
    >
  </template>
</template>

<script setup lang="ts">
import { RouterLink } from "vue-router";
import type {
  CompareCellPart,
  CompareLink,
  CompareVerdict
} from "@/api/products/compare";
import { productRoute } from "@/utils/productIdentity";
import { stockDetailRoute } from "@/utils/stockRoute";
import { valueText, valueUnit } from "../compareModel";

defineOptions({ name: "CompareCell" });

withDefaults(
  defineProps<{
    value: number | string | null;
    unit?: string | null;
    verdict?: CompareVerdict;
    link?: CompareLink | null;
    part?: CompareCellPart | null;
    reference?: string | null;
    percentile?: boolean;
  }>(),
  {
    unit: null,
    verdict: null,
    link: null,
    part: null,
    reference: null,
    percentile: false
  }
);

/** 股票用站内个股路由（裸码补前缀、无收录品类返回空串降级纯文本） */
function cellHref(link?: CompareLink | null): string {
  if (!link) return "";
  if (link.asset_type === "stock") return stockDetailRoute(link.symbol);
  return productRoute({ assetType: link.asset_type, symbol: link.symbol });
}
</script>

<style scoped>
.compare-cell__name {
  display: block;
}

.compare-cell__sub {
  display: block;
  margin-top: 2px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.compare-cell__main {
  display: inline-block;
}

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

.compare-verdict.is-best {
  color: var(--color-rise-ink);
  background-color: var(--brand-100);
}

.compare-verdict.is-close {
  color: var(--text-tertiary-ink);
  background-color: var(--bg-subtle);
}
</style>
