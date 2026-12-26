<script setup lang="ts">
import { computed } from "vue";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import { getTypeLabel } from "@/constants/assetType";
import { productRoute } from "@/utils/productIdentity";
import {
  sourceLabel,
  tone as tierOf,
  TIER_LABEL,
  type AllocPeer
} from "./allocModel";

/**
 * 相关性表格的一行（#980 拆分，#2400 画法，2026-12-19 表格化；
 * 2026-12-26 用户拍板：删「同期交易日」列 + ρ 改「档位短标签 + 数字」）。
 *
 * 产品单元格复用全站唯一的 `ProductDisplay`（compact：名称 + # 代码 + 类型），
 * 整块可点直接进产品详情页；无详情页的品类（如可转债）降级为纯文本，不拼 404 链接。
 * 「持有 / 自选」来源标签放在 ProductDisplay 的元信息行（`#meta` 插槽），
 * 不额外占列——它修饰的是「这只标的与我是什么关系」，与名称同属身份信息。
 *
 * ## 为什么删掉「同期交易日」（2026-12-26，用户口径）
 *
 * 同一市场的标的日频序列天然对齐，重叠天数几乎逐行相同（实测全是 241 天）——
 * 这一列**不区分任何两行**，还占掉 92px 列宽。它真正想解释的是「不同市场的序列
 * 对不齐所以相关性天然偏低」，那属于**标的属性**，故改成在标的名前打 `QDII` Tag：
 * 一眼看出「这只不是同一个市场」，而不是逐行重复一个没人会看的数字。
 *
 * ## 为什么 ρ 不再画条形
 *
 * 发散轨道半宽约 69px，`0.67` 与 `0.72` 条长只差 ≈3.5px，肉眼分不出——这条形
 * 实际上不传达信息。改为「档位短词（集中 / 联动 / 对冲 / 弱）+ 数字」，颜色只做强化：
 * 8px 色点在红/橙之间同样看不出差别，短词是可读文本，不依赖色相（颜色不作唯一编码）。
 * 档位色取四个**跨色相**令牌（红 / 橙 / 靛蓝 / 灰），不同色系才一眼分得开。
 */
const props = defineProps<{
  peer: AllocPeer;
}>();

const tier = computed(() => tierOf(props.peer.correlation));
const tierLabel = computed(() => TIER_LABEL[tier.value]);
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
          <template v-if="peer.is_qdii" #lead>
            <span
              class="pro-alloc__qdii"
              title="QDII / 海外市场：与前一段序列不同市场，相关性天然偏低"
              >QDII</span
            >
          </template>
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
          <template v-if="peer.is_qdii" #lead>
            <span
              class="pro-alloc__qdii"
              title="QDII / 海外市场：与前一段序列不同市场，相关性天然偏低"
              >QDII</span
            >
          </template>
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
        <span class="pro-alloc__tier" :class="`pro-alloc__tier--${tier}`">{{
          tierLabel
        }}</span>
        <span class="pro-alloc__rho"
          >{{ peer.correlation > 0 ? "+" : ""
          }}{{ peer.correlation.toFixed(2) }}</span
        >
      </div>
    </td>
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

/* QDII 标记：标的名前的弱化小标签，说明「不同市场」这一属性 */
.pro-alloc__qdii {
  flex-shrink: 0;
  padding: 0 4px;
  font-size: var(--text-label);
  font-weight: 600;
  line-height: 16px;
  color: var(--color-primary-ink);
  background: var(--color-primary-10);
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
  gap: var(--space-1);
  align-items: center;
  justify-content: flex-end;
}

/* 档位短标签：文字认档 + 跨色相强化（红 / 橙 / 靛蓝 / 灰） */
.pro-alloc__tier {
  flex-shrink: 0;
  padding: 0 6px;
  font-size: var(--text-label);
  font-weight: 600;
  line-height: 18px;
  color: var(--color-neutral);
  background: var(--bg-soft);
  border-radius: var(--radius-xs);
}

/* ρ ≥ 0.8：账面分散而风险集中——危险语义红（与涨跌红 --color-rise 刻意区分，#1602） */
.pro-alloc__tier--danger {
  color: var(--color-danger);
  background: var(--color-danger-20);
}

.pro-alloc__tier--warn {
  color: var(--color-warning-ink);
  background: var(--color-warning-10);
}

/* 反向对冲不是问题，用信息色系冷却语义，别让它看着像告警 */
.pro-alloc__tier--hedge {
  color: var(--color-primary-ink);
  background: var(--color-primary-10);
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

.pro-alloc__row--danger .pro-alloc__rho {
  color: var(--color-danger-ink);
}

.pro-alloc__row--warn .pro-alloc__rho,
.pro-alloc__row--hedge .pro-alloc__rho {
  color: var(--text-primary);
}

.pro-alloc__row--low .pro-alloc__rho {
  font-weight: 400;
  color: var(--text-tertiary-ink);
}
</style>
