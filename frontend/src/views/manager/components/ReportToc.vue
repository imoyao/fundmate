<!--
  报告页章节目录（#4056 报告页锚点修复）。

  ## 为什么不写原生 `<a href="#id">`

  本仓路由是 **hash 模式**（`VITE_ROUTER_HISTORY="hash"`）：`<a href="#review">`
  会把 `location.hash` 从 `#/manager/<code>/report` 直接改成 `#review`，等于把整个
  路由冲掉（跳错/丢页）。且滚动宿主是 layout 的 `.el-scrollbar__wrap`、不是
  window，浏览器默认锚点滚动也不可靠；落点还没让出自绘吸顶目录的高度
  （`spyLine` 只认通用 `.page-nav`，本页是 `.rpt__toc`）。故状态与跳转收口在
  `useManagerReportNav`（复用仓内唯一页内导航引擎 `usePageNav`），本组件只做展示
  投影：条目来自真实渲染的 `nav-*` 锚点，点击 `@click.prevent` 交给调用方，不写
  URL hash。

  ## 条目来源

  由 `usePageNav` 扫容器内真实存在的 `nav-*` 锚点按 DOM 实序生成；报告未加载或
  区块降级时没有对应 section，条目自然不出现（不留死链）。
-->
<script setup lang="ts">
import type { PageNavItem } from "@/composables/usePageNav";

defineOptions({ name: "ReportToc" });

defineProps<{
  items: PageNavItem[];
  activeId: string;
}>();

const emit = defineEmits<{
  (e: "navigate", id: string): void;
}>();
</script>

<template>
  <nav v-if="items.length" class="rpt__toc" aria-label="章节目录">
    <a
      v-for="item in items"
      :key="item.id"
      :href="`#${item.id}`"
      :class="{ 'is-active': item.id === activeId }"
      :aria-current="item.id === activeId ? 'location' : undefined"
      @click.prevent="emit('navigate', item.id)"
      >{{ item.label }}</a
    >
  </nav>
</template>

<style lang="scss" scoped>
.rpt__toc {
  position: sticky;
  top: 0;
  z-index: 2;
  display: flex;
  gap: var(--space-5);
  padding: var(--space-3) 0;
  overflow-x: auto;
  white-space: nowrap;
  background: var(--bg-page);
  border-bottom: 1px solid var(--border-light);
}

.rpt__toc a {
  font-size: var(--text-label);
  color: var(--text-secondary);
  text-decoration: none;
  border-bottom: 2px solid transparent;
}

.rpt__toc a:hover,
.rpt__toc a:focus-visible,
.rpt__toc a.is-active {
  color: var(--brand-700);
  outline: none;
  border-color: var(--brand-700);
}

@media print {
  .rpt__toc {
    display: none;
  }
}
</style>
