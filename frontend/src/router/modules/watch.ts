const Layout = () => import("@/layout/index.vue");

// 1. 「自选」占 rank 2 段（home 0 / asset 1 / watch 2 / record 3 / agent 4）
const BASE_RANK = 2;

// 2. 定义原始配置
//
// 为什么自成一个顶级（2026-11-01）：
//
// 这一组此前叫「我的关注」，是 `/asset` 下的第三个分组目录。三个成员从未属于
// 「资产」——它们的共同点是**还没买、在挑、在盯**：
//   我的自选 = 实时数据表格（我已加入、在盯的标的）
//   特别关注 = 私有思考 + 资产变迁的卡片流（未竟之蹊）
//   同类优选 = 按你的持仓与自选做基金同类排序（在挑的候选）
// 顶级「资产」的字面是「已经在我名下」，把候选池放进去是名实不符；这与曾经把
// 同类优选塞进「品类持仓」是同一种错。搬出来之后两侧都名副其实：
//   资产 = 我的钱怎么摆 / 放在哪 / 算谁的
//   自选 = 我还没买、正在挑的
//
// 附带收益：/watchlist 的点击深度由 3 次降为 2 次（顶级 → 页面），与概览 / 记账
// 两个顶级对齐——此前「资产」是唯一需要展开两次的顶级。
//
// ⚠️ 名字只到「自选」两个汉字：这一级是用户最先扫的一列，短才扫得动；更长的
// 「自选观察」「自选跟踪」都是新造词，语义并不比「自选」更准。
//
// ⚠️ 子级 rank 直接写终值（201/202/203，段式与 record.ts 的 1xx 互不重叠），
// 不套 `createXxxRoutes` 工厂：工厂要为 `routeConfig` / `child` 标 `any`，
// 而 `scripts/guard_ts_any.mjs` 对新文件是零容忍（只减不增）。三条路由手写更直白。
const WatchRouteConfig = {
  path: "/watch",
  name: "Watch",
  component: Layout,
  redirect: "/watchlist",
  meta: {
    icon: "ep:star",
    title: "自选",
    rank: BASE_RANK,
    showLink: true
  },
  children: [
    {
      path: "/watchlist",
      name: "Watchlist",
      component: () => import("@/views/asset/watchlist/index.vue"),
      meta: {
        title: "我的自选",
        icon: "ep:star",
        rank: 201,
        keepAlive: true,
        // 高密度列表页：隐藏布局级页脚，把整块垂直空间交给表格（#1281）
        hideFooter: true,
        // 隐藏右下角「记一笔」FAB：它会压住表格右下角固定操作列（置顶/关注/移除），
        // 入口改由快捷键 N 承担（useQuickEntryHotkey，首次进页自动提示一次）
        hideQuickEntry: true
      }
    },
    {
      // 未竟之蹊：看「私有思考 + 资产变迁」的卡片流，与 /watchlist 的
      // 「实时数据表格」是两个产品（分工见 docs/features/watchlist.md §1.5.7）。
      path: "/the-road-not-taken",
      name: "Favourites",
      component: () => import("@/views/asset/favorites/index.vue"),
      meta: { title: "特别关注", icon: "ep:opportunity", rank: 202 }
    },
    {
      // #167 收尾：按风险指标横向筛的列表页。端点（fund-risk-types /
      // fund-risk-ranking）早已上线，缺的是这个入口——能力在、用户看不到。
      // 它的输入就是你的持仓与自选（页面 subtitle 原话），产出是候选清单，
      // 属「在挑的」而不是「已持有的」。
      path: "/asset/fund-ranking",
      name: "AssetFundRanking",
      component: () => import("@/views/asset/fund-ranking/index.vue"),
      meta: {
        title: "同类优选",
        icon: "ep:histogram",
        rank: 203,
        showLink: true,
        keepAlive: true
      }
    },
    {
      // 自选体检深度页（2026-12-17 重构）：替代自选页内下拉事实卡。
      // 入口走自选页顶部图标区的「自选体检」按钮，不进侧边栏——
      // 保持导航简洁，从自选上下文一个点击直达。
      path: "/asset/fund-checkup",
      name: "AssetFundCheckup",
      component: () => import("@/views/asset/fund-checkup/index.vue"),
      meta: {
        title: "自选体检",
        icon: "ep:data-analysis",
        rank: 204,
        showLink: false,
        keepAlive: true
      }
    },
    {
      // 提醒规则（源 CNB #1684；2026-12-19 并入消息中心统一 shell §13；
      // 2026-12-22 §14 单路由页签，源 CNB #1877）。
      // 面板已并进 `/notifications`（组件内页签），本地址保留为 **redirect**：
      // 它是外部书签与站内入口（自选页「提醒中心」按钮 / 速览抽屉）的落点，删掉等于 404。
      // 带 `?tab=alerts` 入站寻址 ⇒ 落到「提醒规则」那一页（`?tab=` 只读不写）。
      path: "/asset/alert-center",
      // router-orphan-allow: 纯重定向历史别名，站内零入链是设计使然（面板已并入
      // /notifications 单路由）；它存在的唯一目的是承接旧书签与既有跳转。
      name: "AssetAlertCenter",
      redirect: to => ({
        path: "/notifications",
        query: { ...to.query, tab: "alerts" }
      }),
      meta: {
        title: "提醒规则",
        icon: "ep:bell",
        rank: 205,
        showLink: false
      }
    }
  ]
};

// 3. 导出
export default [WatchRouteConfig];
