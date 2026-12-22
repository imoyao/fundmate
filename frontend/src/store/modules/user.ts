import { defineStore } from "pinia";
import {
  type userType,
  store,
  router,
  resetRouter,
  routerArrays,
  storageLocal
} from "../utils";
import { logout } from "@/api/auth";
import { useMultiTagsStoreHook } from "./multiTags";
import { type DataInfo, removeToken, userKey } from "@/utils/auth";
import { supabase } from "@/utils/supabase";
// 对账台快照含用户私有金额（#3963）：401 强退也要清，不能只靠 SIGNED_OUT 事件
import { purgeWorkbenchSnapshots } from "@/views/asset/investment/reconcile-workbench/composables/useWorkbenchSnapshot";
// 演示身份（仅 vite dev 生效，production 构建里 demoActive 恒 false，
// 本分支被 tree-shake，见 utils/demoMode.ts 与 scripts/check_demo_mode_guard.mjs）
import { demoActive, exitDemo } from "@/utils/demoMode";

export const useUserStore = defineStore("pure-user", {
  state: (): userType => ({
    // 头像
    avatar: storageLocal().getItem<DataInfo<number>>(userKey)?.avatar ?? "",
    // 用户名
    username: storageLocal().getItem<DataInfo<number>>(userKey)?.username ?? "",
    // 昵称
    nickname: storageLocal().getItem<DataInfo<number>>(userKey)?.nickname ?? "",
    // 页面级别权限
    roles: storageLocal().getItem<DataInfo<number>>(userKey)?.roles ?? [],
    // 按钮级别权限
    permissions:
      storageLocal().getItem<DataInfo<number>>(userKey)?.permissions ?? [],
    // 是否勾选了登录页的免登录
    isRemembered: false,
    // 登录页的免登录存储几天，默认7天
    loginDay: 7
  }),
  actions: {
    /** 存储头像 */
    SET_AVATAR(avatar: string) {
      this.avatar = avatar;
    },
    /** 存储用户名 */
    SET_USERNAME(username: string) {
      this.username = username;
    },
    /** 存储昵称 */
    SET_NICKNAME(nickname: string) {
      this.nickname = nickname;
    },
    /** 持久化当前资料到 localStorage（user-info），与登录后写入保持一致 */
    persist() {
      const current = storageLocal().getItem<DataInfo<number>>(userKey) ?? {};
      storageLocal().setItem(userKey, {
        ...current,
        avatar: this.avatar,
        username: this.username,
        nickname: this.nickname
      });
    },
    /** 存储角色 */
    SET_ROLES(roles: Array<string>) {
      this.roles = roles;
    },
    /** 存储按钮级别权限 */
    SET_PERMS(permissions: Array<string>) {
      this.permissions = permissions;
    },
    /** 存储是否勾选了登录页的免登录 */
    SET_ISREMEMBERED(bool: boolean) {
      this.isRemembered = bool;
    },
    /** 设置登录页的免登录存储几天 */
    SET_LOGINDAY(value: number) {
      this.loginDay = Number(value);
    },
    /** 登出：统一走后端 /api/auth/logout/，由后端负责服务端作废会话 */
    async logOut() {
      // 演示身份没有 Supabase 会话可作废，且 demoActive 是模块加载时读死的常量：
      // 若照常走 forceLogout，路由守卫（router/index.ts isAuthenticated 判定）仍会
      // 因 demoActive === true 判「已登录」，把 /login 弹回原页——表现为「退出无反应」。
      // 出演示的唯一合法路径是 exitDemo（清 localStorage + 整页 reload 重估身份），
      // 见 utils/demoMode.ts 顶部注释与 docs/dev/demo-account.md §「双态切换」。
      if (demoActive) {
        exitDemo();
        return;
      }
      try {
        const { data } = await supabase.auth.getSession();
        const token = data.session?.access_token ?? null;
        await logout(token);
      } catch (e) {
        // 后端登出失败也不阻塞前端退出
        console.warn("后端退出接口调用失败，仍继续前端清理：", e);
      } finally {
        await this.forceLogout();
      }
    },
    /** 强制退出（401 会话失效时调用）：仅清理本地状态并回登录页，不再请求后端，避免死循环 */
    async forceLogout() {
      this.username = "";
      this.roles = [];
      this.permissions = [];
      removeToken();
      // 对账台快照随登出一起清（幂等；SIGNED_OUT 那条路也会调一次）
      void purgeWorkbenchSnapshots();
      // 先等待本地 Supabase session 清除完成再跳转。若不 await，路由守卫 beforeEach
      // 里 await getSession() 会因竞态读到旧 session，判定仍"已登录"，
      // 把 /login redirect 回原页面（router/index.ts toCorrectRoute），导致必须手动刷新才能退出。
      await supabase.auth.signOut({ scope: "local" }).catch(() => {});
      useMultiTagsStoreHook().handleTags("equal", [...routerArrays]);
      resetRouter();
      router.push({
        path: "/login",
        // #3863：会话失效时把当前页记入 redirect，重新登录后回到原处
        query:
          router.currentRoute.value.fullPath &&
          router.currentRoute.value.fullPath !== "/login"
            ? { redirect: router.currentRoute.value.fullPath }
            : {}
      });
    }
  }
});

export function useUserStoreHook() {
  return useUserStore(store);
}
