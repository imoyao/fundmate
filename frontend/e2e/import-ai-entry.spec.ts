import { expect, test, type Page } from "@playwright/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 回归网：选完账户后必须能在「上传文件」这一步直接进入 AI 识别。
 *
 * 缺陷成因：第 0 步的账户 `@change` 会把向导推到 currentStep=1，
 * 而 AI 入口只存在于第 0 步的 `ImportModeCards` 卡片上——账户选中的瞬间
 * 正好把刚解锁的入口带离视口，用户在第 1 步只能点「更换账户」退回去。
 *
 * 判据因此锚在「第 1 步可见 + 第 1 步的 AI 按钮可点开弹窗」两件事上，
 * 而不是只查源码里有没有按钮（接线错了同样会让按钮点了没反应）。
 */
const IMPORT_URL = "/?e2e=1#/inventory/investment/import";

const LEDGER = {
  id: 7,
  name: "测试证券账户",
  ledger_type: "stock",
  created_at: "2026-09-01T00:00:00Z",
  last_used_at: null
};

async function stubApis(page: Page) {
  await page.route(/\/api\/ledgers\//, route => {
    const isSales = route.request().url().includes("sales-institutions");
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(
        isSales
          ? { data: [], message: "", error_code: 0 }
          : { data: [LEDGER], message: "", error_code: 0 }
      )
    });
  });
  // AI 弹窗打开时会拉额度，打桩成有余额，避免把它变成后端可用性测试
  await page.route(/\/api\/usage\/ocr_import\//, route =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        data: { remaining: 5, quota: 5 },
        message: "ok"
      })
    })
  );
}

test("选账户后上传步可直接打开 AI 识别弹窗，无需返回上一步", async ({
  page,
  context,
  baseURL
}) => {
  // 冷启动 dev server 首次构建较慢，给足整条用例的时限（断言自身仍是 15s）
  test.setTimeout(180_000);
  await injectSupabaseSession(context, baseURL!);
  await stubApis(page);
  const pageErrors: string[] = [];
  page.on("pageerror", error => pageErrors.push(error.message));

  await page.goto(IMPORT_URL, { waitUntil: "commit" });
  await page.locator(".account-select").click();
  await page.getByRole("option", { name: "测试证券账户" }).click();

  // 选账户仍按既有流程进入上传步——这条断言同时钉住「不重排向导语义」
  await expect(page.locator(".upload-step")).toBeVisible();

  const aiEntry = page
    .locator(".upload-step")
    .getByRole("button", { name: "AI 截图/文本识别" });
  await expect(aiEntry).toBeVisible();
  await aiEntry.click();

  const dialog = page.locator(".ai-import-dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("AI 识别交易记录");
  expect(pageErrors).toEqual([]);
});
