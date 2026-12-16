import {
  type RouterHistory,
  type RouteRecordRaw,
  createWebHistory,
  createWebHashHistory
} from "vue-router";
import { router } from "./index";
import { isProxy, toRaw } from "vue";
import { useTimeoutFn } from "@vueuse/core";
import {
  isString,
  cloneDeep,
  isAllEmpty,
  intersection,
  storageLocal,
  isIncludeAllChildren
} from "@pureadmin/utils";
import { buildHierarchyTree } from "@/utils/tree";
import { userKey, type DataInfo } from "@/utils/auth";
import { type menuType, routerArrays } from "@/layout/types";
import { useMultiTagsStoreHook } from "@/store/modules/multiTags";
import { usePermissionStoreHook } from "@/store/modules/permission";
const IFrame = () => import("@/layout/frame.vue");
// https://cn.vitejs.dev/guide/features.html#glob-import
const modulesRoutes = import.meta.glob("/src/views/**/*.{vue,tsx}");

/**
 * 路由 / 菜单树在本文件里真正读取的字段（#2879）。
 * 入口一律用无约束泛型保持调用方传进来的形状（RouteRecordRaw[] / menuType[] / …），
 * 只在这个边界把节点收窄成 RouteLike —— 不放开整个数据形状。
 */
interface RouteLikeMeta {
  rank?: number;
  showLink?: boolean;
  hidden?: boolean;
  roles?: string[];
  fixedTag?: boolean;
  title?: string;
  [key: string]: unknown;
}
interface RouteLike {
  name?: string | symbol;
  path?: string;
  parentId?: unknown;
  meta?: RouteLikeMeta | null;
  children?: RouteLike[];
}
const asRoute = (v: unknown): RouteLike => v as RouteLike;

function handRank(routeInfo: RouteLike) {
  const { name, path, meta } = routeInfo;
  return isAllEmpty(routeInfo.parentId)
    ? isAllEmpty(meta?.rank) ||
      (meta?.rank === 0 && name !== "Home" && path !== "/")
      ? true
      : false
    : false;
}

/** 按照路由中meta下的rank等级升序来排序路由 */
function ascending<T>(arr: T[]): T[] {
  arr.forEach((v, index) => {
    const node = asRoute(v);
    // 确保 meta 存在，如果不存在则初始化为 {}，避免 undefined 错误
    if (!node.meta) {
      node.meta = {};
    }
    // 递归兜底：子路由的 meta 也可能缺失（如 redirect 子路由），同样补 {}
    if (node.children && node.children.length) {
      ascending(node.children);
    }
    // 当rank不存在时，根据顺序自动创建，首页路由永远在第一位
    if (handRank(node)) node.meta.rank = index + 2;
  });
  return arr.sort(
    (a, b) =>
      (asRoute(a).meta?.rank as number) - (asRoute(b).meta?.rank as number)
  );
}

/** 过滤meta中showLink为false或hidden为true的菜单
 * 注意：showLink 为 false 的父级通常是“目录型标题”（如「总览」），自身不可点击，
 * 但只要其下仍有可见子项，就应保留该父级以渲染子菜单，而非整棵删除；
 * hidden 为 true 的节点（如「个人中心」）语义是「不进侧边栏但保留标签页/面包屑」，
 * 与 showLink 对称处理——自身不可见，但若有可见子项仍保留父级渲染子菜单
 * （面包屑读 `breadcrumbMenus`——未经本函数剪枝的完整路由树，见 `filterNoPermissionMenus`；
 * multiTags 只拦 showLink，均不受 filterTree 影响）。
 *
 * 隐藏标记选用约定（#1797 固化——两个字段语义不同，同一意图只打一个，禁止混用）：
 * - 不进菜单且不进标签页 → showLink:false（全屏页默认：/login、/status…；/explore 自 2026-12-16 起进侧栏，故 showLink:true）；
 * - 不进菜单但保留标签页/面包屑 → hidden:true（如「个人中心」；error.ts 的异常页
 *   也用它，系 6484c665b 的定向修复：当时仅父级 showLink:false、子级无标记，
 *   可见子项把父级整棵保留在侧边栏——父子必须同打才能整棵移除）；
 * - 只拦标签页、菜单照常 → hiddenTag（读取点在 multiTags.ts）。
 * （asset.ts 存在 showLink:false 与 hidden:true 双打的冗余写法，行为以 showLink 为准，
 *   新代码勿模仿。） */
function filterTree<T>(data: T[]): T[] {
  const newTree = cloneDeep(data);
  newTree.forEach(v => {
    const node = asRoute(v);
    if (node.children) node.children = filterTree(node.children);
  });
  // 自身不可见（showLink:false 或 hidden:true）且无可见子项的节点才被移除
  return newTree.filter(v => {
    const node = asRoute(v);
    return (
      (node.meta?.showLink !== false && !node.meta?.hidden) ||
      (node.children && node.children.length !== 0)
    );
  });
}

/** 过滤children长度为0的的目录，当目录下没有菜单时，会过滤此目录，目录没有赋予roles权限，当目录下只要有一个菜单有显示权限，那么此目录就会显示 */
function filterChildrenTree<T>(data: T[]): T[] {
  const newTree = cloneDeep(data).filter(
    v => asRoute(v)?.children?.length !== 0
  );
  newTree.forEach(v => {
    const node = asRoute(v);
    if (node.children) node.children = filterTree(node.children);
  });
  return newTree;
}

/** 判断两个数组彼此是否存在相同值 */
function isOneOfArray(a: unknown, b: Array<string>) {
  return Array.isArray(a) && Array.isArray(b)
    ? intersection(a as string[], b).length > 0
      ? true
      : false
    : true;
}

/**
 * 面包屑专用：只按角色过滤，**不**按 showLink / hidden 剪枝（对比 `filterNoPermissionTree`）。
 *
 * 为什么需要第二棵树：面包屑回答「我在哪」，凡是用户能直达的页面都必须在链上——
 * 包括 showLink:false 的录入流程页（导入持仓 / 手动记账 / 录入资产）与 hidden 的
 * 详情页。而侧边栏树 `wholeMenus` 被 `filterTree` 剪掉了它们，面包屑拿它当数据源时
 * 只能「按路径前缀猜父级」或塌回 `route.matched`（首级恒为根 Layout「概览」），
 * 2026-10-30 实机盘查出 7 条错链：
 *
 *   /stocks                    → 概览 / 股票     （应：资产 / 股票）
 *   /investment/manual         → 概览 / 手动记账 （应：记账 / 手动记账）
 *   /asset/asset-entry         → 资产 / 录入资产 （应：记账 / 录入资产）
 *   /fund/004369               → 概览 / 产品详情 （应：产品详情）
 *   …
 *
 * 权限维度仍必须过滤：低权限账号不该从面包屑里看到自己无权访问的页面名。
 */
function filterNoPermissionMenus<T>(data: T[]): T[] {
  const currentRoles =
    storageLocal().getItem<DataInfo<number>>(userKey)?.roles ?? [];
  const newTree = cloneDeep(data).filter(v =>
    isOneOfArray(asRoute(v).meta?.roles, currentRoles)
  );
  newTree.forEach(v => {
    const node = asRoute(v);
    if (node.children) node.children = filterNoPermissionMenus(node.children);
  });
  return newTree;
}

/** 从localStorage里取出当前登录用户的角色roles，过滤无权限的菜单 */
function filterNoPermissionTree<T>(data: T[]): T[] {
  const currentRoles =
    storageLocal().getItem<DataInfo<number>>(userKey)?.roles ?? [];
  const newTree = cloneDeep(data).filter(v =>
    isOneOfArray(asRoute(v).meta?.roles, currentRoles)
  );
  newTree.forEach(v => {
    const node = asRoute(v);
    if (node.children) node.children = filterNoPermissionTree(node.children);
  });
  return filterChildrenTree(newTree);
}

/** 通过指定 `key` 获取父级路径集合，默认 `key` 为 `path` */
function getParentPaths(value: string, routes: RouteRecordRaw[], key = "path") {
  // 深度遍历查找
  function dfs(routes: RouteRecordRaw[], value: string, parents: string[]) {
    for (let i = 0; i < routes.length; i++) {
      const item = routes[i];
      // 返回父级path
      if (item[key] === value) return parents;
      // children不存在或为空则不递归
      if (!item.children || !item.children.length) continue;
      // 往下查找时将当前path入栈
      parents.push(item.path);

      if (dfs(item.children, value, parents).length) return parents;
      // 深度遍历查找未找到时当前path 出栈
      parents.pop();
    }
    // 未找到时返回空数组
    return [];
  }

  return dfs(routes, value, []);
}

/** 查找对应 `path` 的路由信息 */
function findRouteByPath(path: string, routes: RouteRecordRaw[]) {
  let res = routes.find((item: { path: string }) => item.path == path);
  if (res) {
    return isProxy(res) ? toRaw(res) : res;
  } else {
    for (let i = 0; i < routes.length; i++) {
      if (
        routes[i].children instanceof Array &&
        routes[i].children.length > 0
      ) {
        res = findRouteByPath(path, routes[i].children);
        if (res) {
          return isProxy(res) ? toRaw(res) : res;
        }
      }
    }
    return null;
  }
}

/**
 * 全屏 404 catch-all（#1915）。
 *
 * 挂载时机已从「动态路由注册完成后」提前到「createRouter 之后立即挂」：本项目业务路由
 * 全部为静态声明（initRouter 不再下发动态路由），不存在「先匹配、后注册」的误跳 404
 * 场景；反过来若首屏直访未匹配路径时本记录缺失，router-view 为空 → 白屏。
 * vue-router 按路径具体度排序，通配记录不会遮蔽具体路由；resetRouter 会 clearRoutes，
 * 故清空后需由 index.ts 重新补挂。
 */
function addPathMatch() {
  // 按路由 name 判存在（原写法查 "pathMatch"，与实际 name "PageNotFound" 不符，恒为 false）
  if (!router.hasRoute("PageNotFound")) {
    router.addRoute({
      path: "/:pathMatch(.*)*",
      name: "PageNotFound",
      component: () => import("@/views/error/404.vue"),
      meta: {
        title: "404",
        showLink: false
      }
    });
  }
}

/** 处理动态路由（后端返回的路由） */
function handleAsyncRoutes(routeList) {
  if (routeList.length === 0) {
    usePermissionStoreHook().handleWholeMenus(routeList);
  } else {
    formatFlatteningRoutes(addAsyncRoutes(routeList)).map(
      (v: RouteRecordRaw) => {
        // 防止重复添加路由
        if (
          router.options.routes[0].children.findIndex(
            value => value.path === v.path
          ) !== -1
        ) {
          return;
        } else {
          // 切记将路由push到routes后还需要使用addRoute，这样路由才能正常跳转
          router.options.routes[0].children.push(v);
          // 最终路由进行升序
          ascending(router.options.routes[0].children);
          if (!router.hasRoute(v?.name)) router.addRoute(v);
          const flattenRouters = router.getRoutes().find(n => n.path === "/");
          // 保持router.options.routes[0].children与path为"/"的children一致，防止数据不一致导致异常
          flattenRouters!.children = router.options.routes[0].children;
          router.addRoute(flattenRouters!);
        }
      }
    );
    usePermissionStoreHook().handleWholeMenus(routeList);
  }
  if (!useMultiTagsStoreHook().getMultiTagsCache) {
    useMultiTagsStoreHook().handleTags("equal", [
      ...routerArrays,
      ...usePermissionStoreHook().flatteningRoutes.filter(
        v => v?.meta?.fixedTag
      )
    ]);
  }
  addPathMatch();
}

/** 初始化路由：全部业务路由均为静态声明（router/modules），无需后端下发动态路由 */
function initRouter() {
  return new Promise(resolve => {
    handleAsyncRoutes([]);
    resolve(router);
  });
}

/**
 * 将多级嵌套路由处理成一维数组
 * @param routesList 传入路由
 * @returns 返回处理后的一维路由
 */
function formatFlatteningRoutes(routesList: RouteRecordRaw[]) {
  if (routesList.length === 0) return routesList;
  let hierarchyList = buildHierarchyTree(routesList);
  for (let i = 0; i < hierarchyList.length; i++) {
    if (hierarchyList[i].children) {
      hierarchyList = hierarchyList
        .slice(0, i + 1)
        .concat(hierarchyList[i].children, hierarchyList.slice(i + 1));
    }
  }
  return hierarchyList;
}

/**
 * 一维数组处理成多级嵌套数组（三级及以上的路由全部拍成二级，keep-alive 只支持到二级缓存）
 * https://github.com/pure-admin/vue-pure-admin/issues/67
 * @param routesList 处理后的一维路由菜单数组
 * @returns 返回将一维数组重新处理成规定路由的格式
 */
function formatTwoStageRoutes(routesList: RouteRecordRaw[]) {
  if (routesList.length === 0) return routesList;
  const newRoutesList: RouteRecordRaw[] = [];
  routesList.forEach((v: RouteRecordRaw) => {
    if (v.path === "/") {
      newRoutesList.push({
        component: v.component,
        name: v.name,
        path: v.path,
        redirect: v.redirect,
        meta: v.meta,
        children: []
      });
    } else {
      newRoutesList[0]?.children.push({ ...v });
    }
  });
  return newRoutesList;
}

/** 处理缓存路由（添加、删除、刷新） */
function handleAliveRoute({ name }: ToRouteType, mode?: string) {
  switch (mode) {
    case "add":
      usePermissionStoreHook().cacheOperate({
        mode: "add",
        name
      });
      break;
    case "delete":
      usePermissionStoreHook().cacheOperate({
        mode: "delete",
        name
      });
      break;
    case "refresh":
      usePermissionStoreHook().cacheOperate({
        mode: "refresh",
        name
      });
      break;
    default:
      usePermissionStoreHook().cacheOperate({
        mode: "delete",
        name
      });
      useTimeoutFn(() => {
        usePermissionStoreHook().cacheOperate({
          mode: "add",
          name
        });
      }, 100);
  }
}

/** 过滤后端传来的动态路由 重新生成规范路由 */
function addAsyncRoutes(arrRoutes: Array<RouteRecordRaw>) {
  if (!arrRoutes || !arrRoutes.length) return;
  const modulesRoutesKeys = Object.keys(modulesRoutes);
  arrRoutes.forEach((v: RouteRecordRaw) => {
    // 将backstage属性加入meta，标识此路由为后端返回路由
    v.meta.backstage = true;
    // 父级的redirect属性取值：如果子级存在且父级的redirect属性不存在，默认取第一个子级的path；如果子级存在且父级的redirect属性存在，取存在的redirect属性，会覆盖默认值
    if (v?.children && v.children.length && !v.redirect)
      v.redirect = v.children[0].path;
    // 父级的name属性取值：如果子级存在且父级的name属性不存在，默认取第一个子级的name；如果子级存在且父级的name属性存在，取存在的name属性，会覆盖默认值（注意：测试中发现父级的name不能和子级name重复，如果重复会造成重定向无效（跳转404），所以这里给父级的name起名的时候后面会自动加上`Parent`，避免重复）
    if (v?.children && v.children.length && !v.name)
      v.name = (v.children[0].name as string) + "Parent";
    if (v.meta?.frameSrc) {
      v.component = IFrame;
    } else {
      // 对后端传component组件路径和不传做兼容（如果后端传component组件路径，那么path可以随便写，如果不传，component组件路径会跟path保持一致）
      const index = v?.component
        ? modulesRoutesKeys.findIndex(ev => ev.includes(String(v.component)))
        : modulesRoutesKeys.findIndex(ev => ev.includes(v.path));
      v.component = modulesRoutes[modulesRoutesKeys[index]];
    }
    if (v?.children && v.children.length) {
      addAsyncRoutes(v.children);
    }
  });
  return arrRoutes;
}

/** 获取路由历史模式 https://next.router.vuejs.org/zh/guide/essentials/history-mode.html */
function getHistoryMode(routerHistory): RouterHistory {
  // len为1 代表只有历史模式 为2 代表历史模式中存在base参数 https://next.router.vuejs.org/zh/api/#%E5%8F%82%E6%95%B0-1
  const historyMode = routerHistory.split(",");
  const leftMode = historyMode[0];
  const rightMode = historyMode[1];
  // no param
  if (historyMode.length === 1) {
    if (leftMode === "hash") {
      return createWebHashHistory("");
    } else if (leftMode === "h5") {
      return createWebHistory("");
    }
  } //has param
  else if (historyMode.length === 2) {
    if (leftMode === "hash") {
      return createWebHashHistory(rightMode);
    } else if (leftMode === "h5") {
      return createWebHistory(rightMode);
    }
  }
}

/** 获取当前页面按钮级别的权限 */
function getAuths(): Array<string> {
  return router.currentRoute.value.meta.auths as Array<string>;
}

/** 是否有按钮级别的权限（根据路由`meta`中的`auths`字段进行判断）*/
function hasAuth(value: string | Array<string>): boolean {
  if (!value) return false;
  /** 从当前路由的`meta`字段里获取按钮级别的所有自定义`code`值 */
  const metaAuths = getAuths();
  if (!metaAuths) return false;
  const isAuths = isString(value)
    ? metaAuths.includes(value)
    : isIncludeAllChildren(value, metaAuths);
  return isAuths ? true : false;
}

function handleTopMenu(route) {
  if (route?.children && route.children.length > 1) {
    if (route.redirect) {
      return route.children.filter(cur => cur.path === route.redirect)[0];
    } else {
      return route.children[0];
    }
  } else {
    return route;
  }
}

/** 获取所有菜单中的第一个菜单（顶级菜单）*/
function getTopMenu(tag = false): menuType {
  const topMenu = handleTopMenu(
    usePermissionStoreHook().wholeMenus[0]?.children[0]
  );
  tag && useMultiTagsStoreHook().handleTags("push", topMenu);
  return topMenu;
}

export {
  hasAuth,
  getAuths,
  ascending,
  filterTree,
  initRouter,
  getTopMenu,
  addPathMatch,
  isOneOfArray,
  getHistoryMode,
  addAsyncRoutes,
  getParentPaths,
  findRouteByPath,
  handleAliveRoute,
  formatTwoStageRoutes,
  formatFlatteningRoutes,
  filterNoPermissionTree,
  filterNoPermissionMenus
};
