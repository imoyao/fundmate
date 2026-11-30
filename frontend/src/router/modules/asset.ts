import type { RouteConfigWithChildren } from "@/router/types";
const Layout = () => import("@/layout/index.vue");

// 1. 「资产」占 rank 100 段，与 home.ts（0 段）、watch.ts（2 段）、record.ts（3 段）、
//    agent.ts（4 段）彻底隔离。
const BASE_RANK = 100;

// 2. 直接子级 rank 只接受 0~99 的相对值（工厂统一 +100 → 落 100~199）。
//    2026-11-01 起 /asset 是**平铺**结构，「我的关注」已独立成 watch.ts、其余三个分组
//    降级为平级页面，因此孙级段（2xx）不复存在。若有人手写 1xx/2xx 的最终值，这里直接
//    抛错——叠加 BASE_RANK 后会出现「13x ≡ 隐藏详情页」这类跨条目撞键（#2152 的老病）。
const RELATIVE_RANK_LIMIT = 100;

const createAssetRoutes = (routeConfig: RouteConfigWithChildren) => {
  const children = (routeConfig.children ?? []).map(child => {
    const rank = child.meta?.rank;
    if (typeof rank === "number" && rank >= RELATIVE_RANK_LIMIT) {
      throw new Error(
        `[router] ${String(child.name ?? child.path)} 的 rank=${rank} 不是相对值——` +
          `/asset 直接子级请写 0~99，工厂会统一 +${BASE_RANK}`
      );
    }
    return {
      ...child,
      meta: {
        ...child.meta,
        rank: (rank || 0) + BASE_RANK
      }
    };
  });
  return {
    ...routeConfig,
    children
  };
};

// 3. 定义原始配置
//
// 结构（2026-11-01 三次修订）：**平铺，不再有分组目录**。
//
// 判据是顶级名与成员必须互相成立：「资产」= 已经在我名下的东西。由此得两个动作：
//   ① 「我的关注」整组搬出去做一级——它的成员是**还没买的候选池**（我的自选 /
//      特别关注 / 同类优选），放进「资产」属于名实不符，与当初把同类优选塞进
//      「品类持仓」是同一种错。搬走后 watchlist 的点击深度从 3 降到 2。
//   ② 剩下的三个分组（组合策略 / 实物资产 / 账户成员）撤销目录层，叶子直接挂在这里：
//      它们是同一类东西——"我的钱怎么摆、放在哪、算谁的"——分组只增加了点击深度，
//      没有增加区分度。原「组合策略」3 项、「账户成员」2 项本就是纯名词拼接
//      （「组合策略」「账户成员」都解释不了为什么这几项在一起）。
//
// 顺序即语义相近度，成对相邻（不靠目录层也读得出分组）：
//   投资组合 · 策略配置 · 持仓标签 · 定投计划  —— 一篮子的做法
//   账户管理 · 家庭成员                      —— 钱放在哪、算谁的
// （#3232：原「贵金属 · 房产」两个线下资产汇总页已删除——它们本质是固定资产的子类，
//   应收敛进固定资产，而非作为「资产」顶级平级页面。线下资产经「账户管理 → 实物资产
//   账户」进入详情页，或经「全面盘点」的固定资产页签管理。）
//
// ⚠️ 只放**配置与档案**。凡是「把事实录进来」的页面（全面盘点 / 各类导入 /
// 对账单）一律归 record.ts；纯净的读页面（复盘）归 home.ts。
const AssetRouteConfig = {
  path: "/asset",
  name: "Asset",
  component: Layout,
  meta: {
    icon: "ep:coin",
    title: "资产",
    rank: 1, // 模块内相对位置
    showLink: true
  },
  children: [
    {
      path: "/asset/portfolios",
      name: "PortfolioList",
      component: () => import("@/views/asset/portfolio/index.vue"),
      meta: { title: "投资组合", icon: "ep:collection", rank: 1 }
    },
    {
      // 2026-11-30：原「策略分析」正名为「策略配置」。旧名字承诺的是「策略引擎」，
      // 而那时页面里只有按标签分组的持仓表（真策略引擎在记账页的折叠区里，
      // 已一并迁到本页）。现在这一页 = 目标配比（写） + 策略诊断（读），
      // 标签分组另立「持仓标签」——分组的成员是多对多的持仓，与「定规矩」不是一回事。
      path: "/asset/strategies",
      name: "StrategyConfig",
      component: () => import("@/views/asset/strategy-config/index.vue"),
      meta: { title: "策略配置", icon: "ep:set-up", rank: 2 }
    },
    {
      // 持仓标签：按用户自定的标签给持仓分组看表现。**不参与组合收益率计算**，
      // 各组也不可加总（一只持仓可挂多个标签）。它写库（标签 CRUD），故归「资产」
      // 而不是纯读的「概览」；作用域是家庭级（`build_strategy_overview` 只吃 family_id）。
      path: "/asset/tags",
      name: "HoldingTags",
      component: () => import("@/views/asset/tags/index.vue"),
      meta: { title: "持仓标签", icon: "ep:price-tag", rank: 3, showLink: true }
    },
    {
      // #2138：账本能力的「计划层」——先有计划，再有流水。
      // 归「资产」而不是「记账」：定投是**决策/执行**，不是记账事实。
      path: "/asset/recurring",
      name: "AssetRecurring",
      component: () => import("@/views/asset/recurring/index.vue"),
      meta: { title: "定投计划", icon: "ep:calendar", rank: 4 }
    },
    {
      path: "/asset/ledgers",
      name: "AssetLedgers",
      component: () => import("@/views/asset/ledgers/index.vue"),
      meta: { title: "账户管理", icon: "ep:wallet", rank: 5 }
    },
    {
      // #1173：账户归属维度——「这笔钱是谁的」的档案与维护入口。
      // 留在「资产」而不是搬进个人中心：建/编辑账户时 `OwnerMemberSelect` 要选它，
      // 页面自述也是「把账户归属到具体成员」，与用户资料无关。
      path: "/asset/family",
      name: "AssetFamilyMembers",
      component: () => import("@/views/asset/family/index.vue"),
      meta: { title: "家庭成员", icon: "ep:user", rank: 6 }
    },
    // ── 隐藏下钻页（不进菜单，但保留在 /asset 直接子级以维持面包屑锚点）──
    {
      // #1133 路由归并：基金 / 股票 的聚合下钻页收敛为 /funds 与 /stocks，
      // 与「资产总览 → 产品类型」的下钻目标合一。
      // 这两条**不是**可选装饰——`useLedgerList.ts`（点账户里的股票/基金持仓）与
      // `ResultSupplements.vue`（导入结果补录）都按 `{ name: "AssetStocks" }` /
      // `{ name: "AssetFunds" }` 跳转，删掉即静默死链（`check_router_links.mjs` 会报）。
      path: "/stocks",
      name: "AssetStocks",
      component: () => import("@/views/asset/stocks/index.vue"),
      meta: {
        title: "股票",
        icon: "ep:trend-charts",
        rank: 61,
        showLink: false
      }
    },
    {
      path: "/funds",
      name: "AssetFunds",
      component: () => import("@/views/asset/funds/index.vue"),
      meta: { title: "基金", icon: "ep:box", rank: 62, showLink: false }
    },
    // ── 隐藏详情页（不进菜单，但保留在 /asset 直接子级以维持面包屑锚点）──
    {
      path: "/asset/ledgers/:id",
      name: "LedgerDetail",
      component: () => import("@/views/asset/ledgers/detail.vue"),
      meta: {
        title: "账户详情",
        icon: "ep:wallet",
        rank: 31,
        showLink: false,
        hidden: true
      }
    },
    {
      path: "/asset/portfolios/:id",
      name: "PortfolioDetail",
      component: () => import("@/views/asset/portfolio/detail.vue"),
      meta: {
        title: "组合详情",
        icon: "ep:collection",
        rank: 51,
        showLink: false,
        hidden: true
      }
    }
  ]
};

// 4. 导出
export default createAssetRoutes(AssetRouteConfig);
