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

    <div v-else class="matrix-body">
      <!-- 按组分段：同一组只在段首标一次名，卡内不再重复「大盘/主题/情绪」。
           组的次序与成员一律来自后端返回（前端不维护指标清单）。 -->
      <section
        v-for="group in groups"
        :key="group.key"
        class="matrix-group"
        :aria-label="`${group.name}类温度计`"
      >
        <h3 class="matrix-group__title">
          {{ group.name }}
          <span class="matrix-group__count">{{ group.cards.length }}</span>
        </h3>
        <div class="matrix-grid">
          <ThermometerCard
            v-for="card in group.cards"
            :key="card.key"
            :card="card"
            :expanded="selectedKey === card.key"
            @toggle="toggle"
          />
        </div>
      </section>
    </div>

    <ThermometerDetail
      v-if="selected"
      :card="selected"
      :products="productsFor(selected.key)"
    />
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
import { groupCards } from "./thermometerDisplay";

const cards = ref<ThermometerCardData[]>([]);
const products = ref<BoundProduct[]>([]);
const loading = ref(false);
const alertError = ref<string | null>(null);
const selectedKey = ref<string | null>(null);

const groups = computed(() => groupCards(cards.value));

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

/* 组与组之间留 16px，段内标题贴住自己的卡；组标题只说一次组名，
   卡内不再重复（此前一屏 3 张「大盘」并排，用户读不到「同类」这件事）。 */
.matrix-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.matrix-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.matrix-group__title {
  display: flex;
  gap: 6px;
  align-items: baseline;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-secondary);
}

.matrix-group__count {
  font-size: var(--text-label);
  font-weight: 400;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

/* 250px：220px 时三组指标只剩 ~50px/组，汉字被压成竖排（#3585）；
   250px 在 1080 宽下稳定落到 4 列，卡内指标仍有 ~73px/列。 */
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
