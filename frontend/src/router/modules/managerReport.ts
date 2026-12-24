// frontend/src/router/modules/managerReport.ts
/**
 * 基金经理报告页（#4056）。
 *
 * ## 为什么是独立路由而不是详情页里的一个区块
 *
 * 详情页要容 30 多个区块，设计目标是「3 秒扫到那一行」——压字号、压留白、不放大图。
 * 报告要的是「读十分钟」：大字标题、1100px 单栏、图表说话、口径压到页脚。同一份数据
 * 塞进两个容器，后者的排版必然被前者吃掉（这正是 `mgr.html` 与详情页区块差距的来源）。
 *
 * ## 约定
 *
 * - `name: "ManagerReport"` 与 `views/manager/report.vue` 的 `defineOptions({ name })`
 *   **逐字一致**（否则 keep-alive 命中不到，翻回列表会丢滚动位置）；
 * - `showLink: false`：不进侧边栏；入口是经理区块的「完整报告」按钮，属于
 *   `router.push` 函数调用，不产生字面量入链证据，故按 `check_router_links.mjs`
 *   的约定显式标 `router-orphan-allow`；
 * - **不开 keepAlive**：报告页的数据是「当天算的」，缓存一页隔天再看会拿到旧数；
 *   每次进入重取的成本是一次本地查询（序列端点无缓存、无外部调用）。
 */
const ManagerReportRoute = {
  path: "/manager/:mgrCode/report",
  name: "ManagerReport",
  component: () => import("@/views/manager/report.vue"),
  meta: {
    title: "经理研究报告",
    // router-orphan-allow: 入口是经理区块按钮的 router.push（无字面量入链），
    // 且刻意不进侧边栏——报告是「从某个经理点进去」的，不是独立功能入口。
    showLink: false,
    requiresAuth: true
  }
} satisfies RouteConfigsTable;

export default ManagerReportRoute;
