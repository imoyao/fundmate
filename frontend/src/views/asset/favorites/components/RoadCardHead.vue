<!--
  RoadCardHead · 未竟之蹊卡片的身份信息（#980 批 B6 从 `RoadCard.vue` 抽出）

  直接复用全站「产品列」唯一实现 `ProductDisplay`：名称一行 +「# 编码 + 复制」一行。
  经理 / 投顾组合按 ProductDisplay 既有契约传 showCode=false，隐藏无意义的平台编码；
  基金 / 股票 / 可转债 / 指数都显示编码并可一键复制。

  关注天数与标记日期留在第三行元信息；持仓状态不在这里重复（封面右上角胶囊已表达）。
-->
<template>
  <div class="road-head">
    <ProductDisplay
      :name="title"
      :symbol="symbol"
      :type-label="assetType"
      :show-code="showCode"
    />
    <p v-if="favoriteDays != null || favoriteAt" class="road-meta">
      <template v-if="favoriteDays != null"
        >关注 {{ favoriteDays }} 天</template
      >
      <template v-if="favoriteAt">
        <template v-if="favoriteDays != null"> · </template>
        标记于 {{ favoriteAt }}</template
      >
    </p>
  </div>
</template>

<script setup lang="ts">
import ProductDisplay from "@/components/ProductDisplay/index.vue";

defineOptions({ name: "RoadCardHead" });

defineProps<{
  title: string;
  symbol: string;
  /** 是否显示「# 编码 + 复制」；经理 / 投顾组合为 false */
  showCode: boolean;
  /** 资产类别中文标签；空串省掉这一段 */
  assetType: string;
  /** 关注天数；null = 日期缺失或非法，省掉这一段 */
  favoriteDays: number | null;
  /** 标记日期原文（后端字符串，不在前端重新格式化） */
  favoriteAt: string | null;
}>();
</script>

<style scoped>
.road-head :deep(.product-name) {
  display: -webkit-box;
  overflow: hidden;
  text-overflow: ellipsis;
  -webkit-line-clamp: 2;
  font-size: var(--text-body);
  font-weight: 600;
  line-height: 1.4;
  color: var(--text-primary);
  letter-spacing: 0.01em;
  -webkit-box-orient: vertical;
}

.road-meta {
  margin-top: 8px;
  font-size: var(--text-label);
  color: var(--text-secondary);
}
</style>
