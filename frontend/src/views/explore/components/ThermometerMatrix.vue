<!-- frontend/src/views/explore/components/ThermometerMatrix.vue -->
<!--
  温度计矩阵（温度计 × 产品绑定一期）。

  存在的理由：温度计此前只有 4 个「核心指标」硬编码在 useCoreMetrics 里，新增指标
  要改前端映射；且温度与「我持有什么」完全脱钩——数字天天动，用户不看就没价值。

  本组件负责编排：按后端 registry 渲染**全部**温度计（指标清单不在前端维护），
  点开某张卡看它的口径、历史测算与「为什么这只产品被判到这个温度」。
-->
<template>
  <section class="thermometer-matrix">
    <div class="matrix-head">
      <h2 class="matrix-head__title">温度计矩阵</h2>
      <p class="matrix-head__sub">
        每个温度计都对应一类产品；没有相关持仓的温度计不会给你发提醒
      </p>
    </div>

    <div v-if="alertError" class="matrix-error" role="alert">
      跨档提醒写入失败：{{ alertError }}（温度数据本身不受影响）
    </div>

    <div
      v-if="loading && !cards.length"
      class="matrix-skeleton"
      aria-hidden="true"
    >
      <div v-for="i in 4" :key="i" class="skeleton-card" />
    </div>

    <!-- 单栅格连续排列（#3586）：卡片不按组切断，组边界由「组首卡角标 + 同组高亮」
         两个轻通道承担。分组栅格会给每组留下末行空白（24 张时仍是 8 格），
         而债性组只有 1 张卡就吃掉一整行。 -->
    <div v-else class="matrix-grid" @pointerleave="hoveredGroup = null">
      <ThermometerCard
        v-for="item in layout"
        :key="item.card.key"
        :card="item.card"
        :group-label="item.isGroupFirst ? item.groupName : ''"
        :dimmed="hoveredGroup !== null && item.card.group !== hoveredGroup"
        :expanded="selectedKey === item.card.key"
        @toggle="toggle"
        @hover="hoveredGroup = $event"
      />
    </div>

    <ThermometerDetail
      v-if="selected"
      :card="selected"
      :products="productsFor(selected.key)"
    />
    <!-- 持仓拥挤度是「按我的持仓现算」的卡（不落历史）：展开时给逐行业明细，
         读数在矩阵卡上，明细只在这里（口径与后端 portfolio_crowding.py 一一对应） -->
    <PortfolioCrowdingPanel v-if="selected?.key === 'portfolio_crowding'" />
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import {
  getThermometerMatrix,
  type BoundProduct,
  type ThermometerCard as ThermometerCardData
} from "@/api/thermometers";
import ThermometerCard from "./ThermometerCard.vue";
import ThermometerDetail from "./ThermometerDetail.vue";
import PortfolioCrowdingPanel from "./PortfolioCrowdingPanel.vue";
import { flatGrouped } from "./thermometerDisplay";

const cards = ref<ThermometerCardData[]>([]);
const products = ref<BoundProduct[]>([]);
const loading = ref(false);
const alertError = ref<string | null>(null);
const selectedKey = ref<string | null>(null);

const layout = computed(() => flatGrouped(cards.value));
/** 当前悬停的组：非空时异组卡淡化，让「这一组」在人眼里成块出现 */
const hoveredGroup = ref<string | null>(null);

const selected = computed(
  () => cards.value.find(card => card.key === selectedKey.value) ?? null
);

const productsFor = (key: string) => products.value.filter(p => p.key === key);

const toggle = (key: string) => {
  selectedKey.value = selectedKey.value === key ? null : key;
};

const fetchMatrix = async () => {
  loading.value = true;
  try {
    const res = await getThermometerMatrix();
    const data = res.data;
    if (!data) throw new Error("无效响应");
    cards.value = data.items || [];
    products.value = data.products || [];
    alertError.value = data.alert_error ?? null;
  } catch (error) {
    console.warn("获取温度计矩阵失败:", error);
  } finally {
    loading.value = false;
  }
};

onMounted(fetchMatrix);
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.thermometer-matrix {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-bottom: 16px;
}

.matrix-head {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.matrix-head__title {
  font-size: var(--text-heading);
  font-weight: 600;
  color: var(--text-primary);
}

.matrix-head__sub {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.matrix-error {
  padding: 8px 12px;
  font-size: var(--text-label);
  color: var(--color-warning-ink);
  background: color-mix(in srgb, var(--color-warning) 12%, transparent);
  border-radius: 8px;
}

.matrix-grid,
.matrix-skeleton {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
  gap: 12px;
  align-items: stretch;
}

.skeleton-card {
  height: 132px;
  background: var(--bg-soft);
  border-radius: 8px;
}

@include bp.below("md") {
  .matrix-grid,
  .matrix-skeleton {
    grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
  }
}
</style>
