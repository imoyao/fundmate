<!--
  NtOverviewCard · 探市概览档「国家队ETF」锚点卡（2026-12-15 概览 L0 改版）

  形态与恐贪/股债同规格的 MetricCard（1 列），点击切到「国家队ETF」档。
  设计与验收判据：docs/design/explore-overview-l0-v2.md §3.2 / §五。

  数据契约（后端 GET /api/nt-signal/overview/，只读缓存不回源）：
  - top_mover = 最新信号日 |z| 最大的核心类别（不限阈值）；
  - 主数值 / 结论行 / 徽章 / 颜色的全部口径在 ntOverviewModel.ts（纯函数，逐态单测）；
  - 缓存缺失 / 请求失败渲染空态引导，不白屏。

  取数纪律：挂载时请求一次（本站接口）；funddb/fundfof 全量数据仍只在
  进入 ETF 档时由 useNationalTeamData 首次加载，概览不预取。
-->
<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import MetricCard from "@/components/MetricCard/index.vue";
import { getNtSignalOverview, type NtSignalOverview } from "@/api/ntSignal";
import { buildNtOverviewCardView } from "@/views/explore/components/nationalTeam/ntOverviewModel";

const emit = defineEmits<{
  /** 点击卡片：切换到父页面的「国家队ETF」档 */
  "go-etf": [];
}>();

const overview = ref<NtSignalOverview | null>(null);
/** 请求失败（网络/后端不可用）：与缓存缺失同走引导空态，不白屏 */
const failed = ref(false);

onMounted(async () => {
  try {
    const res = await getNtSignalOverview();
    overview.value = res?.data ?? null;
  } catch {
    failed.value = true;
  }
});

const view = computed(() =>
  buildNtOverviewCardView(overview.value, failed.value)
);

function activate(): void {
  emit("go-etf");
}
</script>

<template>
  <div
    class="nt-overview-card"
    role="button"
    tabindex="0"
    :aria-label="view.ariaLabel"
    @click="activate"
    @keydown.enter.prevent="activate"
    @keydown.space.prevent="activate"
  >
    <MetricCard
      title="国家队ETF"
      :value="view.value"
      unit="σ"
      :level="view.levelLabel"
      :level-tone="view.levelTone || undefined"
      :caption="view.conclusion"
      :value-color="view.valueColor || undefined"
    />
  </div>
</template>

<style lang="scss" scoped>
/* 可点击容器：视觉本体是 MetricCard（同恐贪/股债规格），
   这里只补「可点击」的交互语义（cursor / focus 环），不重写卡片样式。 */
.nt-overview-card {
  cursor: pointer;

  &:focus-visible {
    outline: 2px solid var(--color-rise);
    outline-offset: 2px;
    border-radius: var(--radius-lg);
  }
}
</style>
