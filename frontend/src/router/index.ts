// import "@/utils/sso";
import Cookies from "js-cookie";
import { getConfig } from "@/config";
import NProgress from "@/utils/progress";
import { buildHierarchyTree } from "@/utils/tree";
import remainingRouter from "./modules/remaining";
import { useMultiTagsStoreHook } from "@/store/modules/multiTags";
import { usePermissionStoreHook } from "@/store/modules/permission";
import {
  isUrl,
  openLink,
  cloneDeep,
  isAllEmpty,
  storageLocal
} from "@pureadmin/utils";
import {
  addPathMatch,
  ascending,
  getTopMenu,
  isOneOfArray,
  getHistoryMode,
  findRouteByPath,
  handleAliveRoute,
  formatTwoStageRoutes,
  formatFlatteningRoutes
} from "./utils";
import { type Router, type RouteRecordRaw, createRouter } from "vue-router";
import { nextTick } from "vue";
import {
  applyScrollTop,
  consumePopNavigation,
  getScrollWrap,
  installPopNavigationListener,
  resolveScrollTop
} from "./scrollRestore";

// #3864：注册历史导航（后退/前进）监听，供 scrollBehavior 判断恢复方向。
// 必须在 createRouter 前注册——popstate 是比 savedPosition 更可靠的信号（Edge 实测）。
installPopNavigationListener();

/** #3864：fullPath → 容器 scrollTop，路由切换间共享的位置表 */
const scrollPositions = new Map<string, number>();
import {
  type DataInfo,
  userKey,
  removeToken,
  multipleTabsKey
} from "@/utils/auth";
import { getMe, type MeResult } from "@/api/auth";

// ============================================
// 🔥 Supabase 集成
// ============================================
import { supabase } from "@/utils/supabase";
import { demoActive, demoUserProfile } from "@/utils/demoMode";

/** 自动导入全部静态路由，无需再手动引入！匹配 src/router/modules 目录（任何嵌套级别）中具有 .ts 扩展名的所有文件，除了 remaining.ts 文件
 * 如何匹配所有文件请看：https://github.com/mrmlnc/fast-glob#basic-syntax
 * 如何排除文件请看：https://cn.vitejs.dev/guide/features.html#negative-patterns
 */
const modules = import.meta.glob<{ default: RouteRecordRaw }>(
  [
    "./modules/**/*.ts",
    "!./modules/**/remaining.ts",
    // 测试文件不得被当路由模块急加载：spec 在浏览器里执行 vitest suite()
    // 会于应用启动期抛错导致整站白屏（#2152 本地实测）。守卫测试实际
    // 住 src/router/__tests__/，此负向模式防有人把 spec 放回 modules/ 下。
    "!./modules/**/__tests__/**",
    "!./modules/**/*.spec.ts",
    "!./modules/**/*.test.ts"
  ],
  {
    eager: true
  }
);

/** 原始静态路由（未做任何处理） */
const routes: RouteRecordRaw[] = [];

Object.keys(modules).forEach(key => {
  routes.push(modules[key].default);
});

/** 导出处理后的静态路由（三级及以上的路由全部拍成二级） */
export const constantRoutes: Array<RouteRecordRaw> = formatTwoStageRoutes(
  formatFlatteningRoutes(buildHierarchyTree(ascending(routes.flat(Infinity))))
);

/** 初始的静态路由，用于退出登录时重置路由 */
const initConstantRoutes: Array<RouteRecordRaw> = cloneDeep(constantRoutes);

/** 用于渲染菜单，保持原始层级 */
export const constantMenus: Array<RouteRecordRaw> = ascending(
  routes.flat(Infinity)
).concat(...(remainingRouter as RouteRecordRaw[]));

/** 不参与菜单的路由 */
export const remainingPaths = Object.keys(remainingRouter).map(v => {
  return remainingRouter[v].path;
});

/** 创建路由实例 */
export const router: Router = createRouter({
  history: getHistoryMode(import.meta.env.VITE_ROUTER_HISTORY),
  routes: constantRoutes.concat(...(remainingRouter as RouteRecordRaw[])),
  strict: true,
  // #3864：真实滚动容器是 layout 的 .el-scrollbar__wrap，vue-router 的 scrollBehavior
  // 只能操作 window（实测 window.scrollTo 后容器不动），故这里自己按 fullPath 记容器位置：
  // 普通前进置顶、浏览器后退/前进恢复原位置。返回 Promise 等到 nextTick 容器内容换好再设。
  scrollBehavior(to, from, savedPosition) {
    return new Promise(resolve => {
      // 先读离开页位置（此刻容器内容还是旧页，scrollTop 仍是离开时位置）
      const wrap = getScrollWrap();
      const currentTop = wrap?.scrollTop ?? 0;
      // 是否历史导航：popstate 标志优先（hash 路由下 savedPosition 可能为 null），
      // 辅以 savedPosition 有无。只用「有无」，值来自 window 恒 0，够不着容器。
      const isHistoryNav = consumePopNavigation() || savedPosition != null;
      const target = resolveScrollTop(
        scrollPositions,
        from.fullPath,
        to.fullPath,
        currentTop,
        isHistoryNav
      );
      void nextTick(() => {
        applyScrollTop(getScrollWrap, target);
        // 容器位置已由 applyScrollTop 自己设好，不返回 Position——否则 vue-router
        // 还会按它自己的记录再动一次滚动，白白覆盖我们设好的位置。
        resolve(undefined);
      });
    });
  }
});

// #1915：catch-all 随 createRouter 立即挂载——此前它只在登录流程（useLogin → initRouter）
// 里挂上，首屏直访未知路径（会话已存在、不经登录）时 router-view 为空 → 白屏。
addPathMatch();

/** 记录已经加载的页面路径 */
const loadedPaths = new Set<string>();

/** 重置已加载页面记录 */
export function resetLoadedPaths() {
  loadedPaths.clear();
}

/** 重置路由 */
export function resetRouter() {
  router.clearRoutes();
  for (const route of initConstantRoutes.concat(
    ...(remainingRouter as RouteRecordRaw[])
  )) {
    router.addRoute(route);
  }
  // clearRoutes 把 catch-all 一并清掉了，补挂回去（#1915）
  addPathMatch();
  router.options.routes = formatTwoStageRoutes(
    formatFlatteningRoutes(buildHierarchyTree(ascending(routes.flat(Infinity))))
  );
  usePermissionStoreHook().clearAllCachePage();
  resetLoadedPaths();
}

/** 路由白名单（不需要登录即可访问） */
const whiteList = ["/login", "/explore"];

const { VITE_HIDE_HOME } = import.meta.env;

// ============================================
// 🔥 路由守卫（Supabase 认证）
// ============================================
router.beforeEach(async (to: ToRouteType, _from, next) => {
  to.meta.loaded = loadedPaths.has(to.path);

  if (!to.meta.loaded) {
    NProgress.start();
  }

  if (to.meta?.keepAlive) {
    handleAliveRoute(to, "add");
    if (_from.name === undefined || _from.name === "Redirect") {
      handleAliveRoute(to);
    }
  }

  // ============================================
  // 🔥 核心改动：使用 Supabase 验证登录状态
  // ============================================
  const { data } = await supabase.auth.getSession();
  // 演示身份激活（仅 vite dev + localStorage，见 utils/demoMode）：没有 Supabase
  // 会话也算已登录，后端靠 X-User-Id 头解析成演示家庭。生产构建里 DEV 恒为
  // false，此分支被 tree-shake，不存在。
  const isAuthenticated = !!data.session || demoActive;

  // 获取本地存储的用户信息（用于角色/权限判断）
  let userInfo = storageLocal().getItem<DataInfo<number>>(userKey);

  // 演示身份没有 Supabase 用户：用固定档案填充，否则下方 roles 判断会把演示账号踢去 403
  if (demoActive && !userInfo) {
    userInfo = demoUserProfile as unknown as DataInfo<number>;
    storageLocal().setItem(userKey, userInfo);
  }

  // 同步状态：如果 Supabase 有 session 但本地没有 userInfo，则从后端拉取权威资料
  if (isAuthenticated && !userInfo && data.session?.user) {
    // 从 Supabase 用户信息构造 DataInfo
    const supabaseUser = data.session.user;
    // 邮箱/手机号仅作最后兜底（隐私信息，不应常驻顶栏）；优先用后端返回的登录名与昵称
    const fallbackUsername = supabaseUser.email || supabaseUser.phone || "";
    let meData: MeResult["data"] | undefined;
    try {
      const meResp = await getMe();
      meData = meResp.data;
    } catch (e) {
      // 后端取数失败不阻塞登录，回退到 session 兜底信息
      console.warn("获取用户资料失败，回退到 session 信息：", e);
    }
    const userData: DataInfo<number> = {
      // @ts-ignore - 兼容现有类型
      id: supabaseUser.id,
      // 元数据仅兜底 roles（权限判断用），其余字段以后端权威值为准
      roles: supabaseUser.user_metadata?.roles || ["user"],
      ...supabaseUser.user_metadata,
      // 展示名优先昵称，回退登录名；邮箱仅作最后兜底，避免顶栏直接暴露邮箱
      username: meData?.username || fallbackUsername,
      nickname: meData?.nickname || "",
      avatar: meData?.avatar || supabaseUser.user_metadata?.avatar || ""
    };
    storageLocal().setItem(userKey, userData);
    // 也设置 cookie（兼容现有逻辑）
    Cookies.set(multipleTabsKey, "true", { expires: 7 });
    // 同步到 Pinia store：localStorage 写入不会触发顶栏响应式更新，
    // 必须显式 SET_* 才能让右上角（用户名/昵称）即时刷新
    const { useUserStoreHook } = await import("@/store/modules/user");
    const userStore = useUserStoreHook();
    userStore.SET_USERNAME(userData.username || "");
    userStore.SET_NICKNAME(userData.nickname || "");
    if (userData.avatar) userStore.SET_AVATAR(userData.avatar);
  }

  // 如果 Supabase 没有 session，但本地有 cookie，清理掉
  // 演示模式例外：它本来就没有 session，清理会把上面填好的档案一起抹掉
  if (!isAuthenticated && !demoActive && Cookies.get(multipleTabsKey)) {
    removeToken();
  }

  // ============================================
  // 外部链接处理
  // ============================================
  const externalLink = isUrl(to?.name as string);
  if (!externalLink) {
    to.matched.some(item => {
      if (!item.meta.title) return "";
      const Title = getConfig().Title;
      if (Title) document.title = `${item.meta.title} | ${Title}`;
      else document.title = item.meta.title as string;
    });
  }

  // ============================================
  // 未知路径 → 全屏 404（#1915）
  // ============================================
  // 未知路径命中 catch-all（PageNotFound）时，登录 / 游客两态一致直接放行渲染全屏 404。
  // 必须在下方菜单装配与登录分支之前短路：
  // 1. 404 非业务页，不该进标签/菜单装配（否则会给用户塞一个并不在看的标签）；
  // 2. 游客态若落进 whiteList 判断会被弹回 /login，把「页面不存在」藏掉
  //    （验收要求两态首屏直访未知路径都渲染 404）。
  if (to.name === "PageNotFound") {
    next();
    return;
  }

  function toCorrectRoute() {
    whiteList.includes(to.fullPath) ? next(_from.fullPath) : next();
  }

  // ============================================
  // 🔥 登录状态判断（使用 Supabase session）
  // ============================================
  // 登录状态以 Supabase 会话为准（cookie 只是多标签共享标记，非信任依据）
  if (isAuthenticated) {
    // 确保多标签标记 cookie 存在，避免刷新/重开后整树渲染依赖缺失
    if (!Cookies.get(multipleTabsKey)) {
      Cookies.set(multipleTabsKey, "true", { expires: 7 });
    }
    // 🔥 探市页面独立布局，直接放行
    if (to.path === "/explore") {
      next();
      return;
    }
    // ✅ 已登录用户
    if (to.meta?.roles && !isOneOfArray(to.meta?.roles, userInfo?.roles)) {
      next({ path: "/error/403" });
      return;
    }
    if (VITE_HIDE_HOME === "true" && to.fullPath === "/welcome") {
      next({ path: "/error/404" });
    }
    if (_from?.name) {
      if (externalLink) {
        openLink(to?.name as string);
        NProgress.done();
      } else {
        // 菜单兜底（#1565）：静态菜单只与登录态有关，与目标路由无关，故此处按需补齐。
        // _from.name 有值说明是客户端跳转，不会走下方「首次访问」分支；若首屏落在全屏页
        // （/explore 等，守卫在上方提前 return，从不组装菜单），wholeMenus 会一直为空，
        // 侧边栏「消失/没挂载出来」（NavVertical 的 v-loading 常驻且菜单项为 0），
        // 刷新后因为变成首屏直达才恢复正常。
        if (usePermissionStoreHook().wholeMenus.length === 0) {
          usePermissionStoreHook().handleWholeMenus([]);
        }
        toCorrectRoute();
      }
    } else {
      // 首次访问时用静态菜单直接填充，跳过异步拉取
      if (
        usePermissionStoreHook().wholeMenus.length === 0 &&
        to.path !== "/login"
      ) {
        // 统一走标准菜单组装（与登录路径一致），避免「总览」等 showLink:false 目录项丢失
        usePermissionStoreHook().handleWholeMenus([]);
        if (!useMultiTagsStoreHook().getMultiTagsCache) {
          const route = findRouteByPath(
            to.path,
            router.options.routes[0]?.children
          );
          getTopMenu(true);
          if (route && route.meta?.title) {
            if (isAllEmpty(route.parentId) && route.meta?.backstage) {
              const { path, name, meta } = route.children[0];
              useMultiTagsStoreHook().handleTags("push", { path, name, meta });
            } else {
              const { path, name, meta } = route;
              useMultiTagsStoreHook().handleTags("push", { path, name, meta });
            }
          }
        }
      }
      next();
    }
  } else {
    // ❌ 未登录用户
    if (to.path !== "/login") {
      if (
        whiteList.indexOf(to.path) !== -1 ||
        to.meta?.requiresAuth === false
      ) {
        // #1565：此处原有的 `isAuthenticated && wholeMenus.length === 0` 兜底是死代码
        // （本分支 isAuthenticated 恒为 false），菜单兜底已移到上方已登录分支。
        next();
      } else {
        // 清理残留数据
        removeToken();
        // #3863：记下来源页，登录成功后回到原处（redirect 由登录侧 safeRedirect 校验）
        next({ path: "/login", query: { redirect: to.fullPath } });
      }
    } else {
      next();
    }
  }
});

router.afterEach(to => {
  loadedPaths.add(to.path);
  NProgress.done();
});

export default router;
