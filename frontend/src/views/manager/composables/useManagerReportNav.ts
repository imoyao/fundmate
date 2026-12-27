// frontend/src/views/manager/composables/useManagerReportNav.ts
/**
 * 报告页页内导航状态（锚点修复）。
 *
 * 复用 `usePageNav`（仓内唯一滚动/spy 引擎，禁止另写滚动机制）：
 * - 条目 = 容器里真实渲染的 `nav-*` 区块（DOM 实序），未加载/降级即无死链；
 * - 跳转走 `goTo`，不碰 URL hash（本仓 hash 路由下 `<a href="#id">` 会把
 *   `location.hash` 从 `#/manager/<code>/report` 改成 `#id`，直接冲掉路由；
 *   同时 `.el-scrollbar__wrap` 才是滚动宿主，浏览器默认锚点滚动也不可靠）；
 * - `resolveLineOffset` 让出本页自绘吸顶目录 `.rpt__toc` 的高度——`spyLine`
 *   只认通用的 `.page-nav`，不补高度的话落点会被目录条遮挡。
 */
import { ref } from "vue";
import { usePageNav } from "@/composables/usePageNav";

const NAV_LABELS: Record<string, string> = {
  "nav-verdict": "结论",
  "nav-return": "收益",
  "nav-drawdown": "回撤",
  "nav-timing": "超额时机",
  "nav-source": "超额来源",
  "nav-review": "复核条件"
};

export function useManagerReportNav() {
  const container = ref<HTMLElement>();
  const { items, activeId, goTo } = usePageNav(container, {
    labels: NAV_LABELS,
    resolveLineOffset: () =>
      container.value?.querySelector<HTMLElement>(".rpt__toc")?.offsetHeight ??
      0
  });
  return { container, items, activeId, goTo };
}
