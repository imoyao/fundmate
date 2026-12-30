// frontend/src/views/manager/composables/useManagerReportNav.ts
/**
 * 报告页页内导航状态（站点统一形态 B：页头右上角 `PageTocMenu` 下拉）。
 *
 * 复用 `usePageNav`（仓内唯一滚动/spy 引擎，禁止另写滚动机制）：
 * - 条目 = 容器里真实渲染的 `nav-*` 区块（DOM 实序），未加载/降级即无死链；
 * - 跳转走 `goTo`，不碰 URL hash（本仓 hash 路由下 `<a href="#id">` 会把
 *   `location.hash` 从 `#/manager/<code>/report` 改成 `#id`，直接冲掉路由；
 *   同时 `.el-scrollbar__wrap` 才是滚动宿主，浏览器默认锚点滚动也不可靠）；
 * - 定位线由 `scrollGeometry.spyLine()` 自动让出吸顶条高度，无需额外
 *   `resolveLineOffset`（此前自绘 `.rpt__toc` 不被引擎识别才要手动补）；
 * - 连续滚动模式挂载 `PageTocMenu`（`PageHeaderBar #action` 槽），分页模式不挂；
 *   两个模式共用同一份状态，不各自维护高亮。
 */
import { ref } from "vue";
import { usePageNav } from "@/composables/usePageNav";

const NAV_LABELS: Record<string, string> = {
  "nav-verdict": "结论",
  "nav-return": "收益",
  "nav-drawdown": "回撤",
  "nav-timing": "超额时机",
  "nav-source": "超额来源",
  "nav-evidence": "证据核对",
  "nav-review": "复核与附录"
};

export function useManagerReportNav() {
  const container = ref<HTMLElement>();
  const { items, activeId, goTo } = usePageNav(container, {
    labels: NAV_LABELS,
    // `?section=xxx` 深链：等报告异步渲染、锚点进入 items 后再滚动（不靠固定延时）
    sectionQuery: "section"
  });
  return { container, items, activeId, goTo };
}
