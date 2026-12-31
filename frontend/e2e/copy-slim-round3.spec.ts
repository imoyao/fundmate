import { expect, test } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 第三轮文案收敛回归网：把「同一件事说三遍」压成一遍之后，页面必须仍然看得懂、
 * 功能入口一个不少。
 *
 * 判据同样分两半：
 * 1. 旧文案 / 旧类名不许回来。类名取旧代码里真实存在的（`.auth-guide__desc`），
 *    否则 `toHaveCount(0)` 是恒真空断言；
 * 2. 关键控件与信息仍在（跳转 / 关闭）。
 *    只数「文案没了」挡不住「连功能一起删掉」这种回归。
 *
 * 定位一律走 `data-action` 语义锚，不靠随时会被清理的中文文案：
 * 这既让 e2e 不再随文案改动而漂移，也给 AI Agent 提供稳定的 DOM 抓手。
 *
 * 原「自选：缺口横幅」用例已随「持仓不在自选」提示条下线（#3855 解耦后该提示是假警报）。
 */

test.describe("说明文案收敛（第三轮）", () => {
  test.setTimeout(180_000);

  test("探市：已登录引导条收敛成一行，跳转与关闭入口仍在", async ({
    context,
    baseURL,
    page
  }) => {
    await injectSupabaseSession(context, baseURL!);
    await page.goto("/#/explore");

    const guide = page.locator('[data-region="explore-auth-guide"]');
    await expect(guide).toBeVisible({ timeout: 90_000 });

    // 旧实现：标题「可前往自选页管理资产」+ 说明「功能已迁移至自选页」
    // + 按钮「前往自选页」，同一件事说了三遍
    await expect(guide.locator(".auth-guide__desc")).toHaveCount(0);
    await expect(guide.getByText("已登录，可前往自选页管理资产")).toHaveCount(
      0
    );
    await expect(guide).toContainText("已迁至自选页");

    await expect(guide.locator('[data-action="go-watchlist"]')).toBeVisible();
    await expect(guide.locator('[data-action="dismiss"]')).toBeVisible();
  });
});
