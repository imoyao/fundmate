<!--
  PageSkeleton · 页面骨架屏（强制复用，见 docs/design/components.md）
  - 模拟真实页面结构（概览指标卡 / 图表卡 / 表格行），作为内容占位容器，防布局偏移（CLS）。
  - 实现铁律（业界最佳实践）：
    1. 结构一致：形状/数量/宽度与真实内容布局高度一致，非装饰性条条；
    2. 轻量化：纯 CSS background 流光（GPU 加速），不占 JS 主线程，动画 1.8s 慢速；
    3. A11y：根节点 aria-hidden="true"，防止读屏软件朗读占位块；
    4. 阈值控制由使用方负责：请求 ≤200ms 返回时跳过骨架屏（统一实现
       src/composables/useSkeletonThreshold.ts；落地见 views/product/detail.vue）。
-->
<template>
  <div class="page-skeleton" aria-hidden="true">
    <!-- 概览指标卡 -->
    <div v-if="cards > 0" class="page-skeleton__cards">
      <div v-for="i in cards" :key="`card-${i}`" class="page-skeleton__card">
        <div class="page-skeleton__bar page-skeleton__bar--label" />
        <div class="page-skeleton__bar page-skeleton__bar--value" />
      </div>
    </div>

    <!-- 图表卡 -->
    <div v-if="chartCols > 0" class="page-skeleton__chart-row">
      <div
        v-for="i in chartCols"
        :key="`chart-${i}`"
        class="page-skeleton__card page-skeleton__card--chart"
      >
        <div class="page-skeleton__bar page-skeleton__bar--label" />
        <div class="page-skeleton__bar page-skeleton__bar--chart" />
      </div>
    </div>

    <!-- 表格卡：表头 + N 行「指标列 + 两个数值列」，与真实表格同构 -->
    <div v-if="tableRows > 0" class="page-skeleton__card page-skeleton__table">
      <div class="page-skeleton__bar page-skeleton__bar--label" />
      <div class="page-skeleton__thead">
        <div class="page-skeleton__bar page-skeleton__bar--cell" />
        <div class="page-skeleton__bar page-skeleton__bar--cell" />
        <div class="page-skeleton__bar page-skeleton__bar--cell" />
      </div>
      <div v-for="i in tableRows" :key="`row-${i}`" class="page-skeleton__tr">
        <div
          class="page-skeleton__bar page-skeleton__bar--cell page-skeleton__bar--cell-label"
        />
        <div class="page-skeleton__bar page-skeleton__bar--cell" />
        <div class="page-skeleton__bar page-skeleton__bar--cell" />
      </div>
    </div>

    <!-- 产品卡网格：统一尺寸，匹配聚合页真实产品卡网格（#1266 骨架屏尺寸统一） -->
    <div v-if="productCards > 0" class="page-skeleton__product-grid">
      <div
        v-for="i in productCards"
        :key="`pc-${i}`"
        class="page-skeleton__card page-skeleton__product"
      >
        <div class="page-skeleton__bar page-skeleton__bar--label" />
        <div class="page-skeleton__bar page-skeleton__bar--value" />
        <div class="page-skeleton__bar page-skeleton__bar--value" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
withDefaults(
  defineProps<{
    /** 概览指标卡数量，默认 3 */
    cards?: number;
    /** 图表卡列数，默认 2 */
    chartCols?: number;
    /** 表格行数（占位行），默认 6 */
    tableRows?: number;
    /** 产品卡网格数量：用于聚合页骨架屏，统一尺寸卡片，匹配真实产品卡网格 */
    productCards?: number;
  }>(),
  { cards: 3, chartCols: 2, tableRows: 6, productCards: 0 }
);
</script>

<style lang="scss" scoped>
/* 流光本体单一来源：渐变 / 扫光色（--skeleton-wave 令牌）/ keyframes / 减动效降级
   都在 _skeleton.scss 的 wave-bar mixin 里，WatchlistTableSkeleton 共用同一份——
   禁止在本文件另写渐变，否则两处骨架屏的动画节奏会悄悄分叉。 */
@use "@/style/skeleton" as sk;

.page-skeleton {
  display: flex;
  flex-direction: column;
  gap: var(--space-compact);
  padding: var(--space-3) 0;

  /* 卡 / 图表 / 表 用同一 token 卡片语言（与 CardBlock / MetricCard 一致） */
  &__card {
    min-height: 104px;
    padding: var(--space-standard);
    background: var(--bg-card);
    border: 1px solid var(--border-light);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow-raised);
  }

  /* 列数不再写死 3 / 2：`cards=1` 时一张卡应占满整行（旧实现只占 1/3，
     视觉上像「页面缺了两块」，这是对比页骨架看起来怪异的主因之一）。 */
  &__cards {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
    gap: var(--space-compact);
  }

  &__chart-row {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
    gap: var(--space-compact);
  }

  &__card--chart {
    min-height: 260px;
  }

  &__table {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    min-height: 240px;
  }

  &__thead,
  &__tr {
    display: grid;
    grid-template-columns: 24% 1fr 1fr;
    gap: var(--space-compact);
    align-items: center;
  }

  &__thead {
    padding-bottom: var(--space-1);
    border-bottom: 1px solid var(--border-light);
  }

  /* 占位条：纯 CSS 流光（background-size 动画，GPU 合成，不占主线程），1.8s 慢速。
     颜色 / 渐变 / keyframes / prefers-reduced-motion 降级来自 sk.wave-bar（单一来源）。 */
  &__bar {
    height: 14px;

    @include sk.wave-bar;
  }

  &__bar--label {
    width: 40%;
    height: 18px;
  }

  &__bar--value {
    width: 55%;
    height: 24px;
    margin-top: var(--space-3);
  }

  &__bar--chart {
    width: 100%;
    height: 160px;
    margin-top: var(--space-3);
  }

  &__bar--cell {
    width: 100%;
    height: 14px;
  }

  &__bar--cell-label {
    width: 70%;
  }

  /* 产品卡网格：与真实 .card-grid 同列宽，卡片统一尺寸（消除三种尺寸不一致的骨架屏） */
  &__product-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
    gap: var(--space-compact);
  }

  &__product {
    min-height: 150px;
  }
}
</style>
