<!--
  WatchlistMarketBridge · 自选页顶部「市场速览」锚点条（2026-12-16 场景融合）

  背景：自选页分析的是自己的持仓，但看盘时也需要外部市场上下文。原先系统侧
  回探市只有首页温度计一处隐式入口，两块割裂。本组件在自选页顶部放三张锚点卡，
  一点直达探市对应区块（detail / etf / emotion），把「看自己的」与「看市场」接上。

  2026-12-16 密度优化：三张锚点本质是「跳转入口」，不是要细读的指标卡，却套了
  MetricCard 的完整规格（min-height 112 / padding 20 / 32px 数字 / 边框阴影 +
  hover 上浮），三条并列占掉约 130px 版面、观感笨重。改为**单条浅底速览带**：
  数值与单位/徽章同行、标签压到数值上方一行、去掉独立卡壳与上浮动效——高度
  降到约 1/2，三个数值、跳探市落点、空态 "--" 与无障碍语义全部不变。
  不复用/修改 MetricCard：那是跨页共用组件，改它等于改全站（见其 valueColor 注释）。

  取数纪律：只复用探市既有的单例/摘要端点，不重复打接口——
  - 综合温度 / 恐贪：useTemperatureOverview（模块级单例，并发去重）；
  - 国家队ETF：GET /api/nt-signal/overview/（只读缓存，挂载取一次）；
  - 三张卡点击都走站内 router.push，落点见 usePanelSwitch 的 ?view / ?focus 契约。
  空值/失败一律渲染引导空态，不白屏、不显示 0。
-->
<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import TemperatureLevelBadge from "@/components/TemperatureLevelBadge/index.vue";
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

/** 空态统一显示 "--"，不落 0、不白屏（与原 MetricCard.displayValue 同口径） */
const display = (v: number | string | null | undefined): number | string =>
  v !== null && v !== undefined && v !== "" ? v : "--";
</script>

<template>
  <section class="market-bridge" aria-label="市场速览">
    <div
      class="market-bridge__item"
      role="button"
      tabindex="0"
      aria-label="综合市场温度，点击进入探市深度档"
      @click="goExplore({ view: 'detail' })"
      @keydown.enter.prevent="goExplore({ view: 'detail' })"
      @keydown.space.prevent="goExplore({ view: 'detail' })"
    >
      <span class="market-bridge__label">综合市场温度</span>
      <span class="market-bridge__value-row">
        <span class="market-bridge__value">{{
          display(compositeTemperature?.value ?? null)
        }}</span>
        <span class="market-bridge__unit">°</span>
        <TemperatureLevelBadge
          v-if="compositeTemperature?.level"
          :level="compositeTemperature.level"
          size="sm"
        />
      </span>
    </div>

    <div
      class="market-bridge__item"
      role="button"
      tabindex="0"
      :aria-label="ntView.ariaLabel"
      @click="goExplore({ view: 'etf' })"
      @keydown.enter.prevent="goExplore({ view: 'etf' })"
      @keydown.space.prevent="goExplore({ view: 'etf' })"
    >
      <span class="market-bridge__label">国家队ETF</span>
      <span class="market-bridge__value-row">
        <span
          class="market-bridge__value"
          :style="ntView.valueColor ? { color: ntView.valueColor } : undefined"
          >{{ display(ntView.value) }}</span
        >
        <span class="market-bridge__unit">σ</span>
        <TemperatureLevelBadge
          v-if="ntView.levelLabel"
          :level="ntView.levelLabel"
          :tone="ntView.levelTone || undefined"
          size="sm"
        />
        <span v-else class="market-bridge__note">{{ ntView.conclusion }}</span>
      </span>
    </div>

    <div
      class="market-bridge__item"
      role="button"
      tabindex="0"
      aria-label="恐贪指数，点击进入探市行业情绪区块"
      @click="goExplore({ view: 'detail', focus: 'emotion' })"
      @keydown.enter.prevent="goExplore({ view: 'detail', focus: 'emotion' })"
      @keydown.space.prevent="goExplore({ view: 'detail', focus: 'emotion' })"
    >
      <span class="market-bridge__label">市场恐贪</span>
      <span class="market-bridge__value-row">
        <span class="market-bridge__value">{{
          display(fearData?.value ?? null)
        }}</span>
        <span class="market-bridge__note">{{ fearData?.label || "" }}</span>
      </span>
    </div>
  </section>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

/* 单条浅底速览带：三条共享一层底 + 竖向分隔线，取代三张独立卡壳。
   --bg-subtle 是「卡片内条目底纹」（亮/暗两主题均已定义），比 --bg-soft 更淡，
   放在 CardBlock 白色卡片内层次更轻；分隔线只靠 1px border，不引入阴影。 */
.market-bridge {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin-bottom: 12px;
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);

  @include bp.below("md") {
    grid-template-columns: 1fr;
  }

  &__item {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
    padding: 9px 14px;
    cursor: pointer;

    /* 三条并列条目之间的分割线是「卡片内部降权分割」，用 --border-subtle，
       不是页面级左右栏间的分割，故不走 .soft-col-divider（design.md §边框与分割线）。
       md 以上画竖线、以下画横线，above/below 以断点互补，窄屏不会残留孤竖线。 */
    @include bp.above("md") {
      & + & {
        border-left: 1px solid var(--border-subtle);
      }
    }

    @include bp.below("md") {
      & + & {
        border-top: 1px solid var(--border-subtle);
      }
    }

    &:hover {
      background: var(--bg-hover);
    }

    &:focus-visible {
      outline: 2px solid var(--color-rise);
      outline-offset: -2px;
      border-radius: var(--radius-md);
    }
  }

  &__label {
    font-size: var(--text-label);
    color: var(--text-secondary);
    white-space: nowrap;
  }

  /* 数值、单位、徽章/结论必须同排：单位不得甩到下一行 */
  &__value-row {
    display: flex;
    flex-wrap: nowrap;
    gap: 5px;
    align-items: baseline;
    min-width: 0;
  }

  &__value {
    font-family: var(--font-mono);
    font-size: var(--text-num-strong);
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    line-height: 1.1;
    color: var(--text-primary);
    letter-spacing: -0.3px;
    white-space: nowrap;
  }

  /* 结论/等级文案（如「无显著异动（|z|<3）」）：跟在数值后、允许收缩省略，
     保证窄卡不把数值挤出去。 */
  &__note {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
    white-space: nowrap;
  }
}
</style>
