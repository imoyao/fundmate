<template>
  <!-- 对账工作台产品展示：统一复用全站 ProductDisplay，只负责把脏数据适配成它的 props -->
  <div class="recon-product">
    <!-- recon-symbol-allow：symbol 仅透传给 ProductDisplay 显示代码，不拼标题 -->
    <ProductDisplay
      :name="product.name"
      :symbol="product.symbol"
      :show-code="product.showCode"
      compact
    >
      <template v-if="product.note" #meta>
        <span class="recon-product__note" :title="product.note">
          {{ product.note }}
        </span>
      </template>
    </ProductDisplay>
  </div>
</template>

<script setup lang="ts">
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import type { ReconProduct } from "../utils/reconProduct";

defineOptions({ name: "ReconProductDisplay" });

defineProps<{ product: ReconProduct }>();
</script>

<style scoped>
.recon-product {
  min-width: 0;
  max-width: 100%;
}

.recon-product :deep(.product-cell) {
  min-width: 0;
}

.recon-product :deep(.product-name) {
  cursor: inherit;
}

/* 现金说明允许折行：窄表格列里也要读得全「这不是一只产品」 */
.recon-product :deep(.product-meta-row:has(.recon-product__note)) {
  align-items: flex-start;
  height: auto;
  min-height: 20px;
  overflow: visible;
  white-space: normal;
}

.recon-product__note {
  min-width: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}
</style>
