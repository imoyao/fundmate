<script setup lang="ts">
import { computed } from "vue";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import { getTypeLabel } from "@/constants/assetType";
import { productRoute } from "@/utils/productIdentity";
import { barWidth, sourceLabel, tone, type AllocPeer } from "./allocModel";

/**
 * 相关性表格的一行（#980 拆分，#2400 画法，2026-12-19 表格化）。
 *
 * 产品单元格复用全站唯一的 `ProductDisplay`（compact：名称 + # 代码 + 类型），
 * 整块可点直接进产品详情页；无详情页的品类（如可转债）降级为纯文本，不拼 404 链接。
 * 「持有 / 自选」来源标签放在 ProductDisplay 的元信息行（`#meta` 插槽），
 * 不额外占列——它修饰的是「这只标的与我是什么关系」，与名称同属身份信息。
 *
 * 两个维度分工，不能混：
 * - **方向 = 几何**：以 0 轴为界，正相关向右、负相关向左。原实现一律向右，
 *   −0.26 与 +0.66 同观感、只差一个负号——这是 #2400 指出并修复的误导源。
 * - **档位 = 颜色**：ρ ≥ 0.8 危险色（账面分散、风险集中），0.4~0.8 明显联动，
 *   ≤ −0.4 反向对冲用信息色（它不是问题），|ρ| < 0.4 中性弱化。
 */
const props = defineProps<{
  peer: AllocPeer;
}>();

const tier = computed(() => tone(props.peer.correlation));
const width = computed(() => barWidth(props.peer.correlation));
const status = computed(() => sourceLabel(props.peer));
const typeLabel = computed(() => getTypeLabel(props.peer.asset_type || ""));
const detailRoute = computed(() =>
  productRoute({
    assetType: props.peer.asset_type || "",
    symbol: props.peer.symbol
  })
);
const displayName = computed(() => props.peer.name || props.peer.symbol);
</script>

<template>
  <tr class="pro-alloc__row" :class="`pro-alloc__row--${tier}`">
    <td class="pro-alloc__product">
      <RouterLink
        v-if="detailRoute"
        class="pro-alloc__link"
        :to="detailRoute"
        :aria-label="`查看 ${displayName} 详情`"
      >
        <ProductDisplay
          compact
          :name="peer.name || ''"
          :symbol="peer.symbol"
          :type-label="typeLabel"
        >
          <template v-if="status" #meta>
            <span
              class="pro-alloc__status"
              :class="`pro-alloc__status--${status.tone}`"
              :title="status.title"
              >{{ status.text }}</span
            >
          </template>
        </ProductDisplay>
      </RouterLink>
      <div
        v-else
        class="pro-alloc__link pro-alloc__link--plain"
        title="该品类暂无详情页"
      >
        <ProductDisplay
          compact
          :name="peer.name || ''"
          :symbol="peer.symbol"
          :type-label="typeLabel"
        >
          <template v-if="status" #meta>
            <span
              class="pro-alloc__status"
              :class="`pro-alloc__status--${status.tone}`"
              :title="status.title"
              >{{ status.text }}</span
            >
          </template>
        </ProductDisplay>
      </div>
    </td>
    <td class="pro-alloc__corr">
      <div class="pro-alloc__corr-inner">
        <div class="pro-alloc__track">
          <div class="pro-alloc__track-half">
            <div
              v-if="peer.correlation < 0"
              class="pro-alloc__bar"
              :style="{ width }"
            />
          </div>
          <div class="pro-alloc__axis" aria-hidden="true" />
          <div class="pro-alloc__track-half">
            <div
              v-if="peer.correlation >= 0"
              class="pro-alloc__bar"
              :style="{ width }"
            />
          </div>
        </div>
        <span class="pro-alloc__rho">
          {{ peer.correlation > 0 ? "+" : "" }}{{ peer.correlation.toFixed(2) }}
        </span>
      </div>
    </td>
    <td class="pro-alloc__days">{{ peer.overlap_days }} 天</td>
  </tr>
</template>

<style scoped>
.pro-alloc__row td {
  padding: var(--space-2) 0;
  vertical-align: middle;
}

.pro-alloc__row + .pro-alloc__row td {
  border-top: 1px solid var(--border-subtle);
}

.pro-alloc__product {
  padding-right: var(--space-3);
}

.pro-alloc__link {
  display: block;
  min-width: 0;
  color: inherit;
  text-decoration: none;
}

.pro-alloc__link--plain {
  cursor: default;
}

.pro-alloc__link:hover :deep(.product-name),
.pro-alloc__link:focus-visible :deep(.product-name) {
  text-decoration: underline;
}

.pro-alloc__link:focus-visible {
  outline: 2px solid var(--brand-ink);
  outline-offset: 2px;
  border-radius: var(--radius-xs);
}

/* 来源标签（持有 / 自选）：弱化小字色块，与 ProductDisplay 的类型标签同一语言 */
.pro-alloc__status {
  flex-shrink: 0;
  padding: 0 4px;
  font-size: var(--text-label);
  line-height: 16px;
  border-radius: var(--radius-xs);
}

.pro-alloc__status--holding {
  font-weight: 600;
  color: var(--brand-ink);
  background: var(--brand-100);
}

.pro-alloc__status--watch {
  color: var(--text-secondary);
  background: var(--bg-soft);
}

.pro-alloc__corr-inner {
  display: flex;
  gap: var(--space-2);
  align-items: center;
}

.pro-alloc__rho {
  flex-shrink: 0;
  width: 44px;
  font-size: var(--text-mono-small);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
  text-align: right;
}

/* ρ ≥ 0.8：账面分散而风险集中——危险语义红（与涨跌红 --color-rise 刻意区分，#1602） */
.pro-alloc__row--danger .pro-alloc__rho {
  color: var(--color-danger-ink);
}

/* 明显联动 / 反向对冲：提到主文字级，让人看见但不过度刺激 */
.pro-alloc__row--warn .pro-alloc__rho,
.pro-alloc__row--hedge .pro-alloc__rho {
  color: var(--text-primary);
}

/* 关联很弱：弱化到辅助级 */
.pro-alloc__row--low .pro-alloc__rho {
  font-weight: 400;
  color: var(--text-tertiary-ink);
}

/* ===== 发散轨道（#2400）：0 轴居中，正右负左 ===== */
.pro-alloc__track {
  display: flex;
  flex: 1;
  align-items: center;
  min-width: 0;
  height: 10px;
}

.pro-alloc__track-half {
  display: flex;
  flex: 1;
  align-items: center;
  min-width: 0;
  height: 4px;
}

/* 左半轨：条从 0 轴向左生长（右对齐贴轴） */
.pro-alloc__track-half:first-child {
  justify-content: flex-end;
}

.pro-alloc__axis {
  flex-shrink: 0;
  width: 0;
  height: 14px;
  border-left: 1px dashed var(--border-default);
}

.pro-alloc__bar {
  height: 100%;
  background: var(--border-default);
  border-radius: var(--radius-pill);
}

/* 右半轨的条：左端贴 0 轴，圆角留右端 */
.pro-alloc__track-half:last-child .pro-alloc__bar {
  border-radius: var(--radius-pill) 0 0 var(--radius-pill);
}

/* 左半轨的条：右端贴 0 轴，圆角留左端 */
.pro-alloc__track-half:first-child .pro-alloc__bar {
  border-radius: 0 var(--radius-pill) var(--radius-pill) 0;
}

/* 四档配色（#2400）：档位→令牌单一映射，只在此处出现一次 */
.pro-alloc__row--danger .pro-alloc__bar {
  background: var(--color-danger);
}

.pro-alloc__row--warn .pro-alloc__bar {
  background: var(--color-warning-fill);
}

.pro-alloc__row--hedge .pro-alloc__bar {
  background: var(--color-info);
}

.pro-alloc__row--low .pro-alloc__bar {
  background: var(--border-default);
}

.pro-alloc__days {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
  text-align: right;
  white-space: nowrap;
}
</style>
