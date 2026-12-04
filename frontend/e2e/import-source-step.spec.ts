import { expect, test, type Page } from "@playwright/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 回归网：选账户只解锁数据来源，不替用户决定“下一步去哪”。
 *
 * 旧实现的 `onAccountSelected` 在 @change 里直接 `currentStep = 1`，
 * 于是刚解锁的「手动录入 / 负债 / 持仓快照」被一起带离视口；
 * 「上传文件」更是只藏在跳转里，第 0 步根本没有对应卡片。
 * 修法要求：选完账户仍在第 0 步，五种来源都可见，上传源显式可点。
 */
const IMPORT_URL = "/?e2e=1#/inventory/investment/import";
const LEDGER = {
  id: 7,
  name: "测试证券账户",
  ledger_type: "stock",
  created_at: "2026-09-01T00:00:00Z",
  last_used_at: null
};

async function selectAccount(page: Page) {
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
  await page.goto(IMPORT_URL, { waitUntil: "commit" });
  await page.locator(".account-select").click();
  await page.getByRole("option", { name: "测试证券账户" }).click();
}

test("选账户后仍停在第 0 步，五种数据来源都解锁", async ({
  page,
  context,
  baseURL
}) => {
  test.setTimeout(180_000);
  await injectSupabaseSession(context, baseURL!);
  await selectAccount(page);

  await expect(page.locator(".import-mode-cards")).toBeVisible();
  await expect(page.locator(".upload-step")).toHaveCount(0);
  const cards = page.locator(".import-mode-cards .mode-card");
  await expect(cards).toHaveCount(5);
  for (const name of [
    "上传交易文件",
    "AI 截图/文本识别",
    /录入股票交割单|手动批量录入/,
    "录入负债 / 应收款",
    "导入持仓快照"
  ]) {
    await expect(
      page.locator(".import-mode-cards").getByRole("button", { name })
    ).toBeEnabled();
  }
});

test("第 0 步的上传文件入口能进入上传步", async ({
  page,
  context,
  baseURL
}) => {
  test.setTimeout(180_000);
  await injectSupabaseSession(context, baseURL!);
  await selectAccount(page);

  await page
    .locator(".import-mode-cards")
    .getByRole("button", { name: "上传交易文件" })
    .click();
  await expect(page.locator(".upload-step")).toBeVisible();
});
