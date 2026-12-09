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
 */
const rawMode = import.meta.env.VITE_DEMO_MODE as string | undefined;
const rawUserId = import.meta.env.VITE_DEMO_USER_ID as string | undefined;

/** 是否处于演示模式（dev + 显式开关）。 */
export const isDemoMode = import.meta.env.DEV && rawMode === "1";

/** 演示用户在本地的 users.id（后端 X-User-Id 头用它定位家庭）。 */
export const demoUserId = (rawUserId ?? "").trim();

/** 演示用户展示信息：没有 Supabase session，顶栏要有个名字，不能空着。 */
export const demoUserProfile = {
  id: Number(demoUserId) || 0,
  username: "演示用户",
  nickname: "演示用户",
  avatar: "",
  roles: ["admin"]
};
