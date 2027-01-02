<!--
  ProductHeaderSubtitle · 详情页页头副标题（2027-01 首屏重构）

  把「身份」收进页头：`代码 + 复制` · 类型标签 · `已持有` 状态徽章。
  - 代码只在品类有可对外使用的编码时展示（组合 / 经理类是内部编码，展示无意义；
    判定复用 `showsCodeItem`，#2228）；
  - 类型标签：基金取 `fund-profile.fund_type`（如「指数型-股票」「混合型」，与概览卡
    共用同一次缓存请求，不新增请求）；其余品类走 `assetTypeLabel`；
  - 「已持有」是不可点的状态徽章（不做「点了滚去持仓卡」的假交互，也不带向下箭头）；
  - 不再显示孤零零的品类词「基金」——那是旧副标题的全部内容，无信息量。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import CopyCodeButton from "@/components/CopyCodeButton/index.vue";
import { assetTypeLabel } from "@/composables/useEnumLabels";
import type { ProductResolveResult } from "@/api/products";
import { fetchFundProfile } from "./productProfileCache";
import { showsCodeItem } from "./productIdentityFacts";

const props = defineProps<{
  product: ProductResolveResult;
}>();

const assetType = computed(() =>
  (props.product.asset_type || "").trim().toLowerCase()
);
const isFund = computed(() => assetType.value === "fund");
const showCode = computed(() => showsCodeItem(props.product.asset_type));
const fundType = ref<string | null>(null);
let seq = 0;

watch(
  () => [props.product.symbol, assetType.value] as const,
  async ([symbol, type]) => {
    const token = ++seq;
    fundType.value = null;
    if (type !== "fund" || !symbol) return;
    try {
      const profile = await fetchFundProfile(symbol);
      if (token === seq) fundType.value = profile.fund_type;
    } catch {
      // 档案取不到时类型标签缺席（不编造品类词）
    }
  },
  { immediate: true }
);

const typeLabel = computed(() =>
  isFund.value
    ? (fundType.value ?? "")
    : assetTypeLabel(props.product.asset_type)
);
</script>

<template>
  <div class="pd-sub">
    <span v-if="showCode" class="pd-sub__code">
      <span class="pd-sub__code-k">代码</span>
      <span class="pd-sub__code-v">{{ product.symbol }}</span>
      <CopyCodeButton :value="product.symbol" label="复制产品代码" />
    </span>
    <span v-if="showCode && typeLabel" class="pd-sub__dot" aria-hidden="true" />
    <span v-if="typeLabel" class="pd-sub__type">{{ typeLabel }}</span>
    <span v-if="product.has_position === true" class="pd-sub__hold">
      <i aria-hidden="true" />已持有
    </span>
  </div>
</template>

<style scoped>
.pd-sub {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.pd-sub__code {
  display: inline-flex;
  gap: 6px;
  align-items: center;
}

.pd-sub__code-k {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.pd-sub__code-v {
  font-family: var(--font-number, monospace);
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

/* 页头副标题里的复制按钮常显（不在列表行内，无 hover 场景） */
.pd-sub__code :deep(.copy-code-btn) {
  width: 22px;
  height: 22px;
  opacity: 1;
}

.pd-sub__dot {
  width: 3px;
  height: 3px;
  background: var(--text-tertiary-ink);
  border-radius: var(--radius-pill);
}

.pd-sub__type,
.pd-sub__hold {
  display: inline-flex;
  gap: 5px;
  align-items: center;
  padding: 1px var(--space-2);
  font-size: var(--text-label);
  line-height: 1.5;
  white-space: nowrap;
  background: var(--bg-subtle);
  border-radius: var(--radius-pill);
}

.pd-sub__type {
  color: var(--text-secondary);
}

/* 「已持有」是持仓状态：用信息色字 + 同色圆点，与涨跌红绿解耦 */
.pd-sub__hold {
  font-weight: 500;
  color: var(--color-info-ink);
}

.pd-sub__hold i {
  width: 6px;
  height: 6px;
  background: currentcolor;
  border-radius: var(--radius-pill);
}
</style>
