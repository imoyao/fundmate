<!--
  WatchlistMarketBridge · 自选页顶部「市场速览」锚点条（2026-12-16 场景融合）

  背景：自选页分析的是自己的持仓，但看盘时也需要外部市场上下文。原先系统侧
  回探市只有首页温度计一处隐式入口，两块割裂。本组件在自选页顶部放三张锚点卡，
  一点直达探市对应区块（detail / etf / emotion），把「看自己的」与「看市场」接上。

  取数纪律：只复用探市既有的单例/摘要端点，不重复打接口——
  - 综合温度 / 恐贪：useTemperatureOverview（模块级单例，并发去重）；
  - 国家队ETF：GET /api/nt-signal/overview/（只读缓存，挂载取一次）；
  - 三张卡点击都走站内 router.push，落点见 usePanelSwitch 的 ?view / ?focus 契约。
  空值/失败一律渲染引导空态，不白屏、不显示 0。
-->
<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import MetricCard from "@/components/MetricCard/index.vue";
import { useTemperatureOverview } from "@/composables/temperature/useTemperatureOverview";
import { getNtSignalOverview, type NtSignalOverview } from "@/api/ntSignal";
import { buildNtOverviewCardView } from "@/views/explore/components/nationalTeam/ntOverviewModel";

const router = useRouter();

// 温度单例：与探市页共享同一份数据，本组件挂载触发一次（并发去重，不重复请求）
const { compositeTemperature, fearData, fetchTemperature } =
  useTemperatureOverview();
onMounted(() => {
  void fetchTemperature();
});

// 国家队ETF 摘要端点（只读缓存，本站接口，非第三方跨域）
const ntOverview = ref<NtSignalOverview | null>(null);
const ntFailed = ref(false);
onMounted(async () => {
  try {
    const res = await getNtSignalOverview();
    ntOverview.value = res?.data ?? null;
  } catch {
    ntFailed.value = true;
  }
});
const ntView = computed(() =>
  buildNtOverviewCardView(ntOverview.value, ntFailed.value)
);

const goExplore = (query?: Record<string, string>) =>
  router.push({ path: "/explore", query });
</script>

<template>
  <section class="market-bridge" aria-label="市场速览">
    <div
      class="market-bridge__card"
      role="button"
      tabindex="0"
      aria-label="综合市场温度，点击进入探市深度档"
      @click="goExplore({ view: 'detail' })"
      @keydown.enter.prevent="goExplore({ view: 'detail' })"
      @keydown.space.prevent="goExplore({ view: 'detail' })"
    >
      <MetricCard
        title="综合市场温度"
        :value="compositeTemperature?.value ?? null"
        unit="°"
        :level="compositeTemperature?.level || ''"
        :caption="
          compositeTemperature ? '点击进入探市看详细指标' : '进入探市查看'
        "
      />
    </div>

    <div
      class="market-bridge__card"
      role="button"
      tabindex="0"
      aria-label="国家队ETF份额异动，点击进入探市国家队ETF档"
      @click="goExplore({ view: 'etf' })"
      @keydown.enter.prevent="goExplore({ view: 'etf' })"
      @keydown.space.prevent="goExplore({ view: 'etf' })"
    >
      <MetricCard
        title="国家队ETF"
        :value="ntView.value"
        unit="σ"
        :level="ntView.levelLabel"
        :level-tone="ntView.levelTone || undefined"
        :caption="ntView.conclusion"
        :value-color="ntView.valueColor || undefined"
      />
    </div>

    <div
      class="market-bridge__card"
      role="button"
      tabindex="0"
      aria-label="恐贪指数，点击进入探市行业情绪区块"
      @click="goExplore({ view: 'detail', focus: 'emotion' })"
      @keydown.enter.prevent="goExplore({ view: 'detail', focus: 'emotion' })"
      @keydown.space.prevent="goExplore({ view: 'detail', focus: 'emotion' })"
    >
      <MetricCard
        title="市场恐贪"
        :value="fearData?.value ?? null"
        :caption="fearData?.label || '进入探市看行业恐贪快照'"
      />
    </div>
  </section>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.market-bridge {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);

  @include bp.below("md") {
    grid-template-columns: 1fr;
  }

  &__card {
    cursor: pointer;

    &:focus-visible {
      outline: 2px solid var(--color-rise);
      outline-offset: 2px;
      border-radius: var(--radius-lg);
    }
  }
}
</style>
