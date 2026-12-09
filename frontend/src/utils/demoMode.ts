/**
 * 演示模式（docs/dev/demo-account.md §6）：**只在 vite dev 下生效**。
 *
 * 为什么门禁写成 `import.meta.env.DEV && VITE_DEMO_MODE === "1"`：
 * `import.meta.env.DEV` 在 production 构建里是编译期常量 `false`，整段分支会被
 * tree-shake 掉——即使有人把 `VITE_DEMO_MODE=1` 写进 `.env.production`，
 * 打出来的包里也不会存在「跳过登录」这条路径（`scripts/check_demo_mode_guard.mjs`
 * 再兜一道，见 CI）。
 *
 * 与后端的关系：后端 `core/auth.py` 的 `X-User-Id` 旁路本来就存在，且只在
 * `APP_ENV=development` 生效。这里只是「把演示用户 id 带上」，没有新增任何免登录逻辑。
 *
 * 双态切换（2026-12-09）：`VITE_DEMO_MODE=1` 只是**能力开关**（登录页出现
 * 「演示账户进入」按钮），是否真的以演示身份运行由 localStorage 决定——
 * 真实账户与演示账户在同一个 dev 会话里切换，不需要重启 `pnpm dev`：
 * - 进演示：登录页点按钮 → 写 localStorage + reload，此后请求带 `X-User-Id`；
 * - 出演示：顶栏点「演示账户」徽章 → 清 localStorage + reload，回到 Supabase 登录态。
 * 后端 development 下 X-User-Id 优先于 JWT，所以「演示中仍带着真实 token」也不会串号。
 */

const rawMode = import.meta.env.VITE_DEMO_MODE as string | undefined;
const rawUserId = import.meta.env.VITE_DEMO_USER_ID as string | undefined;

/** 本地存储键：当前是否处于演示身份（值 = 演示用户的 users.id）。 */
const ACTIVE_USER_KEY = "fm-demo-active-user";

/** 是否具备演示能力（dev + 显式开关）。能力 ≠ 正在以演示身份运行。 */
export const isDemoMode = import.meta.env.DEV && rawMode === "1";

/** 演示用户在本地的默认 users.id（进演示时的兜底身份）。 */
export const demoUserId = (rawUserId ?? "").trim();

/** 当前会话是否处于演示身份（模块加载时读一次：切换 = 写 localStorage + reload，无需响应式）。 */
export const demoActive = isDemoMode && !!localStorage.getItem(ACTIVE_USER_KEY);

/** 当前生效的演示用户 id；未激活演示身份时返回空串（请求拦截器据此决定是否带 X-User-Id）。 */
export function getActiveDemoUserId(): string {
  if (!isDemoMode) return "";
  return (localStorage.getItem(ACTIVE_USER_KEY) ?? "").trim();
}

/** 以演示身份进入（登录页按钮 / dev 工具调用）。跳根路径而非裸 reload：
 *  登录页没有布局导航，原地刷新会停在登录页看不到顶栏徽章。 */
export function enterDemo(): void {
  localStorage.setItem(ACTIVE_USER_KEY, demoUserId || "1");
  location.href = "/";
}

/** 退出演示身份，回到真实账户（顶栏徽章点击）。跳根路径让守卫统一分流：
 *  无 Supabase 会话 → 弹回登录页；有会话 → 直接回到真实账户首页。 */
export function exitDemo(): void {
  localStorage.removeItem(ACTIVE_USER_KEY);
  location.href = "/";
}

/** 演示用户展示信息：没有 Supabase session，顶栏要有个名字，不能空着。 */
export const demoUserProfile = {
  id: Number(demoUserId) || 0,
  username: "演示用户",
  nickname: "演示用户",
  avatar: "",
  roles: ["admin"]
};
