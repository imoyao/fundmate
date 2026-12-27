<!--
  ExploreDetailToc · 探市「深度」档页内导航宿主（复用 usePageNav + PageTocMenu，不新写一套）。

  ## 为什么挂在 PageHeaderBar 的 #action 槽
  PageTocMenu 的悬浮判定依赖 `.page-header` 祖先（滚出后转视口右上角悬浮，
  见 components/PageTocMenu/index.vue 的 evaluate()）；深度档内容容器本身没有
  `.page-header`，故本组件放到页面级页头里，而锚点扫描容器指向深度档 DOM。

  ## 锚点从哪来
  usePageNav 扫 `#panel-detail` 内真实存在的 `nav-*` 锚点（见 ExploreDetailPanel.vue），
  按 DOM 序出列表；异步区块挂载 / 卸载由 MutationObserver 补扫，不留死链。
  标签与各区块 SectionHeader 标题逐字一致（读屏与视觉同一套词汇）。
-->
<script setup lang="ts">
import { nextTick, onMounted, ref } from "vue";
import PageTocMenu from "@/components/PageTocMenu/index.vue";
import { usePageNav } from "@/composables/usePageNav";

defineOptions({ name: "ExploreDetailToc" });

/** 锚点 id → 导航标签，与 ExploreDetailPanel 各区块 SectionHeader / 卡片标题一致 */
const NAV_LABELS: Record<string, string> = {
  "nav-dashboard": "综合温度",
  "nav-thermometer": "温度计矩阵",
  "nav-trend": "综合温度趋势",
  "nav-rank": "行业 / 赛道排行",
  "nav-emotion": "行业恐贪",
  "nav-pbroe": "行业 PB-ROE",
  "nav-score": "本周值得投",
  "nav-stockbond": "股债性价比",
  "nav-signal": "本周信号",
  "nav-metrics": "全部市场温度指标",
  "nav-asset": "大类资产观察"
};

/** 深度档区块容器（nav-* 锚点的父节点）。懒挂载，nextTick 后再取。 */
const container = ref<HTMLElement | undefined>();

const { items, activeId, goTo } = usePageNav(container, {
  labels: NAV_LABELS
});

onMounted(() => {
  // ExploreDetailPanel 与 PageHeaderBar 同帧渲染，深度档 DOM 可能晚一帧落位
  void nextTick(() => {
    container.value = document.getElementById("panel-detail") ?? undefined;
  });
});
</script>

<template>
  <PageTocMenu
    v-if="items.length > 1"
    :items="items"
    :active-id="activeId"
    @navigate="goTo"
  />
</template>
