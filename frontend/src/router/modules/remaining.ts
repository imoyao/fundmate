const Layout = () => import("@/layout/index.vue");

export default [
  {
    path: "/login",
    name: "Login",
    component: () => import("@/views/login/index.vue"),
    meta: {
      title: "登录",
      showLink: false
    }
  },
  // 全屏重置密码（忘记密码邮件回跳页）：不经过 Layout，未登录可直达
  {
    path: "/reset-password",
    name: "ResetPassword",
    component: () => import("@/views/login/reset-password.vue"),
    meta: {
      title: "重置密码",
      showLink: false,
      requiresAuth: false
    }
  },
  // 🔥 探市·研究 —— 独立全屏页面，不经过 Layout
  // （原两条全屏异常页路由是 error.ts 的零入链重复实现，已随 #1797 删除，统一走 /error/*。）
  {
    path: "/explore",
    name: "Explore",
    component: () => import("@/views/explore/index.vue"),
    meta: {
      title: "探市",
      // 2026-12-16 接入侧栏常驻入口：showLink 只管「进不进菜单」，与
      // requiresAuth / 全屏布局无关（守卫按 to.path 放行，见 router/index.ts:259）。
      // 点菜单项走 SidebarLinkItem 的站内 router-link → push('/explore') →
      // 离开 Layout 进入全屏探市页；isRemaining('/explore') 命中不生成标签。
      showLink: true,
      icon: "ep:compass",
      // 顶级 rank 显式钉在账本精灵(4)之后：概览0/资产1/自选2/记账3/账本精灵4/
      // 探市5，error(9) 不可见。不写会靠 ascending 的数组序兜底，位置随模块顺序漂移。
      rank: 5,
      requiresAuth: false // 探市免登录（D4），与 /temperature 写法统一（#822）
    }
  },
  // 旧「温度计」独立入口（2026-09-12 方案 D 收敛）：重定向到探市「深度」档。
  // 保留该 path 以承接外部已分享链接与历史书签；页面组件已并入 /explore，
  // 因此不再有 component（原 @/views/temperature/index.vue 已迁移为
  // views/explore/components/ExploreDetailPanel.vue）。
  {
    path: "/temperature",
    // router-orphan-allow: 这条路由**天生就是孤儿**，零站内入链是设计使然 ——
    // 它存在的唯一目的就是承接外部已分享链接与历史书签（见上方注释），
    // 站内早已不再指向它。删掉它等于让所有旧书签落到 404。
    name: "Temperature",
    // 字符串形式：本数组是字面量，函数式 redirect 会被 TS 统一推断成 string（TS2322）
    redirect: "/explore?view=detail",
    meta: {
      title: "市场温度计",
      showLink: false,
      requiresAuth: false // 探市免登录（D4），与后端 /api/temperature/* 白名单一致
    }
  },
  // 系统状态（#1720 建页；#1795 health→status 命名收敛；#1799 全屏公开页；#1802 归位一级路径）。
  // 路径就是 `/status`：status page 属站点根下的短路径（GitHub 即 /status），
  // 再套一层 /system 既无第二个兄弟页可挂，也让「系统」与「状态」语义重复。
  // 与探市同族：不经 Layout（无侧边栏），自带 MarketHeader + SiteLegalBar 外壳，免登录
  // （与后端 /api/health 白名单口径一致）。
  {
    path: "/status",
    name: "Status",
    component: () => import("@/views/status/index.vue"),
    meta: {
      title: "系统状态",
      showLink: false,
      requiresAuth: false
    }
  },
  // 旧路径归位（承接历史书签与外链，勿删）：/system/health 为原始路径，
  // /system/status 为 #1795 的中间态。
  {
    path: "/system/status",
    name: "SystemStatusLegacy",
    redirect: "/status",
    // router-orphan-allow: 纯 redirect 历史别名，站内零入链是设计使然 —— 只承接
    // 旧书签 / 外链（#1795 中间态），用户从站内任何地方都不该走到它，跳转后落在 /status。
    meta: {
      title: "系统状态",
      showLink: false,
      requiresAuth: false
    }
  },
  {
    path: "/system/health",
    name: "SystemHealthLegacy",
    redirect: "/status",
    // router-orphan-allow: 同上 —— /system/health 是 #1720 原始路径，纯 redirect
    // 别名承接历史书签与外链，站内零入链、跳转后落 /status，保留勿删。
    meta: {
      title: "系统状态",
      showLink: false,
      requiresAuth: false
    }
  },
  // 个人中心 —— 应用内页面，挂在 Layout 下（不走全屏）
  {
    path: "/profile",
    name: "ProfileParent",
    component: Layout,
    redirect: "/profile",
    meta: {
      title: "个人中心",
      hidden: true // 不进侧边栏菜单，但从导航栏头像进入；hidden 不拦截标签页
    },
    children: [
      {
        path: "/profile",
        name: "Profile",
        component: () => import("@/views/profile/index.vue"),
        meta: {
          title: "个人中心",
          hidden: true
        }
      }
    ]
  },
  // 数据连接（MCP 连接管理）—— 与 /profile 同族的 hidden 路由：挂在 Layout 下但不进侧边栏，
  // 由导航栏头像菜单进入。路径不可改：后端 OAuth 回调成功后的默认回跳地址就是
  // `/settings/mcp-connections`（services/mcp/views.py::_success_redirect）。
  {
    path: "/settings/mcp-connections",
    name: "McpConnectionsParent",
    component: Layout,
    redirect: "/settings/mcp-connections",
    meta: {
      title: "数据连接",
      hidden: true
    },
    children: [
      {
        path: "/settings/mcp-connections",
        name: "McpConnections",
        component: () => import("@/views/mcp-connections/index.vue"),
        meta: {
          title: "数据连接",
          hidden: true
        }
      }
    ]
  },
  // 通知设置（站内提醒设置中心，2026-12-18；2026-12-19 并入消息中心统一 shell §13）——
  // 与 /profile 同族的 hidden 路由：挂在 Layout 下但不进侧边栏，
  // 入口在消息中心页签「通知设置」与提醒规则页的「通知设置」按钮。
  // 只放「怎么提醒我」（弹窗开关 / 静音类别 / 查看频率），不是顶级菜单。
  {
    path: "/settings/notifications",
    name: "NotificationSettingsParent",
    component: Layout,
    redirect: "/settings/notifications",
    meta: {
      title: "通知设置",
      hidden: true
    },
    children: [
      {
        path: "/settings/notifications",
        name: "NotificationSettings",
        component: () => import("@/views/notifications/settings/index.vue"),
        meta: {
          title: "通知设置",
          hidden: true
        }
      }
    ]
  },
  {
    path: "/settings/ai-model",
    name: "AiModelSettingsParent",
    component: Layout,
    redirect: "/settings/ai-model",
    meta: {
      title: "AI 模型",
      hidden: true
    },
    children: [
      {
        path: "/settings/ai-model",
        name: "AiModelSettings",
        component: () => import("@/views/ai-model/index.vue"),
        meta: {
          title: "AI 模型",
          hidden: true
        }
      }
    ]
  },
  {
    path: "/redirect",
    component: Layout,
    meta: {
      title: "加载中...",
      showLink: false
    },
    children: [
      {
        path: "/redirect/:path(.*)",
        name: "Redirect",
        component: () => import("@/layout/redirect.vue"),
        meta: {
          title: "Redirect",
          showLink: false
        }
      }
    ]
  }
] satisfies Array<RouteConfigsTable>;
