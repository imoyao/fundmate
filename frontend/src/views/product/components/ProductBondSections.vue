<script setup lang="ts">
import { ref, watch } from "vue";
import type { BondProfileResult } from "@/api/products";
import { fetchBondProfile } from "./productProfileCache";
import { hasAdjustCard, hasClauseCard } from "./bondProfileModel";
import ProductBondClauseSection from "./ProductBondClauseSection.vue";
import ProductBondAdjustSection from "./ProductBondAdjustSection.vue";

/**
 * 详情页「可转债条款博弈」容器（#1875）：取数一次，分发给两张纯展示卡。
 *
 * ## 为什么有这层容器
 *
 * 两张卡（条款与强赎 / 下修历史）共用一个端点 `GET /api/products/bond-profile/`
 * ——一次请求取完条款快照 + 下修历史。若各卡自行取数，就是同一次浏览对同一端点
 * 发两次请求（同 `ProductHoldingsSections` 的由来）。
 *
 * ## 取数走缓存（与首屏 hero 锚点共用同一次请求）
 *
 * `productProfileCache.fetchBondProfile` 做 memo + in-flight 去重：识别卡里
 * 的「现价」锚点也要同一份，两处挂载不会发两次请求（#1734 的既定范式）。
 *
 * ## 门控：无数据整块不渲染
 *
 * - 取数失败 / 接口 404 → 两张卡都不渲染（不摆空框、不报错，不影响详情页其余区块）；
 * - 「条款与强赎」卡由 `hasClauseCard` 单独门控（四类强赎字段全空即不渲染）；
 * - 「下修历史」卡只要 `adjust` 存在就渲染——空态由卡内三态文案承担
 *   （未回填 / 确无下修 / 抓取失败，见 `bondProfileModel.adjustViewState`）。
 *
 * 锚点 id 用 prop 显式下发（多根组件吃不到父级 attribute fallthrough）。
 */
const props = defineProps<{
  /** 可转债代码（裸 6 位 / `SH113050` / `113050.SH`，后端归一） */
  symbol: string;
  /** 页内导航锚点 id（挂在容器根上：两张卡同属一个「条款博弈」区域，共用一个入口） */
  anchorId?: string;
}>();

const profile = ref<BondProfileResult | null>(null);
let seq = 0;

async function load() {
  const token = ++seq;
  if (!props.symbol) {
    profile.value = null;
    return;
  }
  try {
    const data = await fetchBondProfile(props.symbol);
    if (token === seq) profile.value = data;
  } catch {
    // 未收录 / 网络异常：静默降级，两张卡都不渲染（不影响详情页其余区块）
    if (token === seq) profile.value = null;
  }
}

watch(() => props.symbol, load, { immediate: true });
</script>

<template>
  <!-- 单根容器：#1968 页内导航的锚点宿主（多根吃不到父级的 id）。无数据 / 失败时
       整个容器不渲染 —— 与「无数据整块不渲染，不留空框」的验收口径一致。 -->
  <div v-if="profile" :id="anchorId" class="product-bond">
    <ProductBondClauseSection
      v-if="hasClauseCard(profile)"
      :profile="profile"
    />
    <ProductBondAdjustSection
      v-if="hasAdjustCard(profile.adjust)"
      :adjust="profile.adjust"
    />
  </div>
</template>

<style scoped>
/* 与 .product-detail__main 同一套纵向节奏（gap 由容器给，见 detail.vue） */
.product-bond {
  display: flex;
  flex-direction: column;
  gap: var(--space-5);
}
</style>
