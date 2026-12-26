<script setup lang="ts">
import { computed, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import {
  getRelatedSymbols,
  type RelatedSymbolLink,
  type RelatedSymbolsResult
} from "@/api/products";
import { productRoute } from "@/utils/productIdentity";
import ProductEtfCompare from "./ProductEtfCompare.vue";

/**
 * 详情页「关联标的」区块（#1976 · 设计 §6 / 数据策略 L4 关联关系类）。
 *
 * 展示同一底层资产的跨渠道同义标的：指数 ↔ 场内 ETF ↔ 场外联接基金。
 * 关系表 `channel_links` 存**有向**关系，本区块拿到的已按裸代码双向展开——
 * 站在指数侧看到 ETF，站在 ETF 侧看到指数 + 联接，**称呼随角色变化**
 * （「同标的 ETF」/「跟踪指数」/「场外联接」），前端不自行推断方向。
 *
 * 降级（数据策略：按需取 + 可降级）：
 * - 无关联 → 渲染 `—`，**不用「0 个」**（与全表「无数据一律 —」一致）；
 * - 关系靠名称匹配建立，落库口径覆盖率约 66.4%（跨境 / 商品 ETF 的跟踪标的
 *   不在 `index_catalog` 内，缺口见 #1419），故「没有关联」不等于「没有对应标的」，
 *   故给一句定调说明，避免用户误判为数据缺失。
 *
 * 跳转：关联标的的品类由其代码前缀决定不了（关系表存裸代码），故按后端返回的
 * `peer_role` 决定路径段 —— `etf` → `/etf/`、`feeder` → `/fund/`。
 * #1974 之前这里一律跳 `/fund/`，把场内 ETF 错标成了场外基金（URL 说 fund、实际是
 * etf）；`index` 那端因尚无详情页（#2028 卡在 #1407 估值长历史口径）拿到空串，
 * 降级为**不可点击的纯文本**——宁可不可点，也不给一个点进去就404 的链接。
 */
const props = defineProps<{
  /** 标准化 symbol（`SH510300`）或裸代码均可——后端按裸代码匹配 */
  symbol: string;
  /** 本标的品类（#2504）：后端按它定关系侧别，避免裸代码跨品类误挂（缺省退回旧口径） */
  assetType?: string;
}>();

const loading = ref(false);
const related = ref<RelatedSymbolsResult | null>(null);
const failed = ref(false);

const DASH = "—";

/** 按 label 分组，保持后端给定的顺序（groups 已去重） */
const grouped = computed(() => {
  const data = related.value;
  if (!data?.links.length) return [];
  return data.groups
    .map(label => ({
      label,
      items: data.links.filter((x: RelatedSymbolLink) => x.label === label)
    }))
    .filter(g => g.items.length > 0);
});

/** 有关联 ETF 才挂对比表（#2275）：feeder 不进对比，避免无意义的空块与外部请求 */
const hasEtfLinks = computed(() =>
  (related.value?.links ?? []).some(
    (x: RelatedSymbolLink) => x.peer_role === "etf"
  )
);

/**
 * 对端角色 → 详情页路径段（#1974）。`index` 故意保留为 `index`：它不在
 * `DETAIL_ASSET_TYPES` 白名单里，`productRoute` 会返回空串，由模板降级为纯文本。
 * 不在此处自行「猜」指数该跳哪个品类——映射表只有 `productIdentity` 一份。
 */
const PEER_ASSET_TYPE: Record<RelatedSymbolLink["peer_role"], string> = {
  index: "index",
  etf: "etf",
  feeder: "fund",
  fund: "fund",
  stock: "stock"
};

/** 空态说明随品类变化（#2504）：股票侧按持股市值取前 20 只基金；其余按名称匹配 */
const emptyHint = computed(() =>
  props.assetType === "stock"
    ? "（持股基金按持股市值列前 20 只；取不到时显示 —）"
    : "（关联关系按名称匹配建立，跨境与商品类标的可能尚未覆盖）"
);

/** 无详情页时的说明（挂 title，避免无解释地「点不动」） */
const NO_DETAIL_TITLE = "该品类暂无详情页";

/** 关联标的的跳转路径；无详情页的品类返回空串，调用方据此渲染成纯文本 */
function linkTo(item: RelatedSymbolLink) {
  return productRoute({
    assetType: PEER_ASSET_TYPE[item.peer_role],
    symbol: item.code
  });
}

async function load() {
  if (!props.symbol) return;
  loading.value = true;
  failed.value = false;
  try {
    const res = await getRelatedSymbols({
      symbol: props.symbol,
      asset_type: props.assetType
    });
    related.value = res.data;
  } catch {
    // 关联关系是补充信息，取不到不该让详情页不可用
    related.value = null;
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

watch(() => `${props.symbol}|${props.assetType ?? ""}`, load, {
  immediate: true
});
</script>

<template>
  <CardBlock class="rel-section">
    <SectionHeader title="关联标的" />

    <p v-if="loading" class="rel-section__hint">正在读取关联标的…</p>

    <p v-else-if="failed" class="rel-section__hint">
      {{ DASH }}
    </p>

    <p v-else-if="!related?.links.length" class="rel-section__hint">
      {{ DASH }}
      <span class="rel-section__hint-note">{{ emptyHint }}</span>
    </p>

    <div v-else class="rel-section__groups">
      <div v-for="g in grouped" :key="g.label" class="rel-section__group">
        <h4 class="rel-section__subtitle">{{ g.label }}</h4>
        <ul class="rel-section__list">
          <li v-for="item in g.items" :key="`${item.link_type}-${item.code}`">
            <RouterLink
              v-if="linkTo(item)"
              class="rel-section__link"
              :to="linkTo(item)"
            >
              {{ item.name || item.code }}
            </RouterLink>
            <span
              v-else
              class="rel-section__link rel-section__link--plain"
              :title="NO_DETAIL_TITLE"
              >{{ item.name || item.code }}</span
            >
          </li>
        </ul>
      </div>
    </div>

    <!-- #2275 · P0：同标的 ETF 的购买决策对比表（无关联 ETF 时不挂载不请求） -->
    <ProductEtfCompare
      v-if="!loading && !failed && hasEtfLinks"
      :symbol="symbol"
    />
  </CardBlock>
</template>

<style lang="scss" scoped>
.rel-section {
  &__hint {
    margin: 0;
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
  }

  /* 覆盖率说明跟在「—」后面，避免单独一行像报错 */
  &__hint-note {
    margin-left: 4px;
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
  }

  &__groups {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  &__subtitle {
    margin: 0 0 var(--space-2);
    font-size: var(--text-label);
    color: var(--text-secondary);
  }

  &__list {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    padding: 0;
    margin: 0;
    list-style: none;
  }

  &__link {
    display: inline-flex;
    align-items: center;
    padding: 4px 10px;
    font-size: var(--text-label);
    color: var(--text-primary);
    text-decoration: none;
    background: var(--bg-muted);
    border-radius: var(--radius-sm);
    transition: background-color 0.2s ease;

    &:hover,
    &:focus-visible {
      background: var(--bg-hover);
    }

    /* 键盘焦点必须可见（#1838 可访问性） */
    &:focus-visible {
      outline: 2px solid var(--brand-700);
      outline-offset: 2px;
    }

    /* 无详情页的品类（#1974，如指数）：形态与链接一致避免布局抖动，但不假装可点 */
    &--plain {
      color: var(--text-tertiary-ink);
      cursor: default;

      &:hover {
        background: var(--bg-muted);
      }
    }
  }
}
</style>
