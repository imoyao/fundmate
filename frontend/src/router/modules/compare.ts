/**
 * 产品对比页路由（#1969 · PR #1971）。
 *
 * 路由顺序硬约束：`ProductDetail` 的 `/:assetType/:symbol` 会吞掉
 * `/compare/fund` 这类两段路径，因此本路由 rank（6）必须排在
 * `ProductDetail`（product.ts 显式 rank 7）之前；两者都声明显式 rank，
 * 不再依赖模块数组顺序兜底（#2152 的教训）。`showLink: false`：临时工具页，不进侧边栏。
 */
const ProductCompareRoute = {
  path: "/compare/:assetType?",
  name: "ProductCompare",
  component: () => import("@/views/compare/index.vue"),
  meta: {
    title: "产品对比",
    showLink: false,
    rank: 6,
    requiresAuth: true
  }
} satisfies RouteConfigsTable;

export default ProductCompareRoute;
