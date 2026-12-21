/**
 * 登录失效回原页 + 收藏续做接线（#3863）。
 *
 * 断言四处接线存在（源码静态）：
 *   1. 路由守卫跳 /login 带 redirect=来源页；
 *   2. forceLogout（401）带 redirect=当前页；
 *   3. 登录成功用 safeRedirect 校验 redirect 后回跳，无合法值才 /welcome；
 *   4. 探市未登录收藏存意图 + onMounted 续做。
 *
 * 判据纪律：断言完整子串，不是裸标识符。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const router = read("../../../router/index.ts");
const user = read("../../../store/modules/user.ts");
const login = read("../composables/useLogin.ts");
const explore = read("../../explore/composables/useExploreWatchlist.ts");

describe("登录失效回原页（#3863）", () => {
  it("守卫跳 login 带 redirect=来源页", () => {
    expect(router).toContain("query: { redirect: to.fullPath }");
  });

  it("forceLogout 带 redirect=当前页", () => {
    expect(user).toContain("router.currentRoute.value.fullPath");
    expect(user).toContain("redirect:");
  });

  it("登录成功经 safeRedirect 校验后回跳，无合法值回 /welcome", () => {
    expect(login).toContain(
      'import { safeRedirect } from "@/utils/safeRedirect"'
    );
    expect(login).toContain("safeRedirect(route.query.redirect)");
    expect(login).toContain('"/welcome"');
  });

  it("探市未登录收藏存意图 + onMounted 续做", () => {
    expect(explore).toContain("pending_collect_after_login");
    expect(explore).toContain("sessionStorage.setItem");
    expect(explore).toContain("resumePendingCollect");
    expect(explore).toContain("onMounted(() =>");
  });
});
