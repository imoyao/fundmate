import { expect, test } from "./fixtures/test";

/**
 * 演示账户双态切换（docs/dev/demo-account.md §6，2026-12-09）。
 *
 * 验的是只有真浏览器能证的链路：登录页入口按钮 → localStorage 身份 →
 * 路由守卫放行 + 顶栏徽章 → 请求头带 `X-User-Id` → 点徽章退出回登录页。
 * 这些状态跨「守卫 / 拦截器 / 布局」三层，单测 mock 掉任何一层都等于把
 * 出问题的那层挖掉（同 #1568 取舍）。
 *
 * 为什么 mock `/api/**` 而不打真后端：本仓 e2e 不依赖后端（playwright.config.ts
 * 头注释）。桩顺带把每个请求的 `x-user-id` 头记下来——这是「拦截器在演示身份
 * 下真的带头、退出后真的不带」的直接证据，比断言 UI 状态更硬。
 *
 * 前置：playwright.config.ts 的 webServer.env 注入 `VITE_DEMO_MODE=1`
 * （可用 E2E_DEMO_MODE=0 关掉，本用例会因入口按钮缺失而红，属预期）。
 * 不注入 `VITE_DEMO_USER_ID`：enterDemo 兜底写 "1"，正好验证兜底分支。
 */

const STORAGE_KEY = "fm-demo-active-user";

test.describe("演示账户双态切换", () => {
  // 冷启动首次编译整套依赖可能超过默认 20s（同其他 spec 的取舍）
  test.setTimeout(180_000);

  test("登录页入口 → 进演示（徽章 + X-User-Id 头）→ 退出回登录页", async ({
    page
  }) => {
    /** 每个打向后端的请求所带的 x-user-id 头（undefined = 未带头） */
    const seenUserIds: (string | undefined)[] = [];
    await page.route(
      url => new URL(url).pathname.startsWith("/api/"),
      async route => {
        seenUserIds.push(route.request().headers()["x-user-id"]);
        // 回 500 而不是空数据：组件对请求失败走 catch（静默降级），
        // 对「200 但形状不对的空 data」会在渲染里炸出未捕获异常——
        // 本用例只关心身份头，不关心页面内容，500 是最干净的桩。
        await route.fulfill({
          status: 500,
          contentType: "application/json",
          body: JSON.stringify({ code: 500, message: "e2e stub" })
        });
      }
    );

    // 1. 游客态打开登录页：演示入口可见（能力开关生效）
    await page.goto("/#/login");
    const enterButton = page.getByRole("button", { name: "演示账户进入" });
    await expect(enterButton).toBeVisible();

    // 2. 点击进演示：写 localStorage + 跳根路径 → 守卫以演示身份放行，布局渲染
    // 先记下进演示前已看到的请求数：登录页可能一个 /api/ 请求都不发（环境相关，
    // msedge + 冷编译下实测恒为 0 条），「第一条必须 undefined」的写法会假红；
    // 语义保留为「进演示前看到的所有请求都没带身份」（0 条时真空为真）。
    const preDemoCount = seenUserIds.length;
    await enterButton.click();
    await expect(page.locator(".navbar")).toBeVisible({ timeout: 60_000 });
    expect(
      await page.evaluate(key => localStorage.getItem(key), STORAGE_KEY)
    ).toBe("1");

    // 顶栏徽章可见（演示身份的可见标识，也是退出入口）
    const badge = page
      .locator(".navbar")
      .getByText("演示账户", { exact: true });
    await expect(badge).toBeVisible();

    // 3. 硬证据：演示身份下的请求都带 X-User-Id: 1（拦截器真的换了身份）
    await expect
      .poll(() => seenUserIds.filter(id => id === "1").length > 0, {
        timeout: 30_000,
        message: "进演示后没有任何请求携带 X-User-Id，拦截器未生效"
      })
      .toBe(true);
    // 且不混入无身份请求（进演示前看到的请求全部没有身份头）
    expect(
      seenUserIds.slice(0, preDemoCount).every(id => id === undefined)
    ).toBe(true);

    // 4. 点徽章退出：清 localStorage + 跳根路径 → 无会话弹回登录页，入口按钮再现
    await badge.click();
    await expect(enterButton).toBeVisible({ timeout: 60_000 });
    expect(
      await page.evaluate(key => localStorage.getItem(key), STORAGE_KEY)
    ).toBeNull();
  });

  test("演示态点头像下拉「退出系统」也能退出（不能静默无反应）", async ({
    page
  }) => {
    await page.route(
      url => new URL(url).pathname.startsWith("/api/"),
      async route =>
        await route.fulfill({
          status: 500,
          contentType: "application/json",
          body: JSON.stringify({ code: 500, message: "e2e stub" })
        })
    );

    // 进演示（与上一用例同链路）
    await page.goto("/#/login");
    const enterButton = page.getByRole("button", { name: "演示账户进入" });
    await expect(enterButton).toBeVisible();
    await enterButton.click();
    await expect(page.locator(".navbar")).toBeVisible({ timeout: 60_000 });

    // 打开头像下拉菜单，点「退出系统」——这是守卫/菜单/演示身份三层的交叉路径：
    // 修复前 forceLogout 不清演示身份，守卫把 /login 弹回原页，表现为点击无反应
    await page.locator(".navbar .el-dropdown-link").first().click();
    const logoutItem = page.getByRole("menuitem", { name: "退出系统" });
    await expect(logoutItem).toBeVisible();
    await logoutItem.click();

    // 判据：真的退到了登录页（入口按钮再现）且演示身份被清掉，二者缺一不可
    await expect(enterButton).toBeVisible({ timeout: 60_000 });
    expect(
      await page.evaluate(key => localStorage.getItem(key), STORAGE_KEY)
    ).toBeNull();
  });
});
