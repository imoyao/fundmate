/**
 * MarketHeader 共享配置
 * 探市（含概览/深度两档）/ 投资概览 等独立全屏页面使用同一套品牌与导航。
 *
 * 2026-09-12 方案 D：原「温度计」独立入口已收敛为探市页内的「深度」档，
 * 故从导航移除；页内切换入口见 views/explore/index.vue 的胶囊 Tab。
 */

import { computed } from "vue";
import { useRouter } from "vue-router";
import { useAuthState } from "@/composables/useAuthState";

export const MARKET_LOGO = "多多贝";

export function useMarketHeaderNavs() {
  const router = useRouter();
  const { isAuthenticated } = useAuthState();

  // computed 而非快照：登录态由 useAuthState 单例异步初始化（首屏 false → 拿到
  // session 后 true），快照会让「返回工作台」按钮在刷新后登录态下永远不出现。
  // 未登录不插「返回工作台」——否则点击会被路由守卫弹到 /login（守卫只对
  // /explore、/status 等 requiresAuth:false 的全屏页放行，/welcome 需要登录）。
  return computed(() => [
    {
      label: "探市",
      type: "link" as const,
      onClick: () => router.push("/explore")
    },
    ...(isAuthenticated.value
      ? [
          {
            label: "返回工作台",
            type: "link" as const,
            onClick: () => router.push("/welcome")
          }
        ]
      : []),
    {
      label: "自选",
      type: "primary" as const,
      onClick: () => router.push("/watchlist")
    }
  ]);
}
