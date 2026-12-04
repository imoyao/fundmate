import { expect, test, type Page } from "@playwright/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 回归网：选账户不再自动跳步，数据来源入口都留在第 0 步且可直接进 AI。
 *
 * 旧实现把「解锁入口」和「跳到上传步」绑在同一个 @change 上：
 * 账户一选中，刚解锁的 AI / 手动 / 负债卡片全被带离视口。
 * 现在选完账户仍停在第 0 步，AI 卡片就地可点，上传步的 AI 入口保留作为备选。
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
  await page.route(/\/api\/usage\/txn_import\//, route =>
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

test("选账户后停在第 0 步，AI 卡片可直接打开识别弹窗", async ({
  page,
  context,
  baseURL
}) => {
  test.setTimeout(180_000);
  await injectSupabaseSession(context, baseURL!);
  await stubApis(page);
  const pageErrors: string[] = [];
  page.on("pageerror", error => pageErrors.push(error.message));

  await page.goto(IMPORT_URL, { waitUntil: "commit" });
  await page.locator(".account-select").click();
  await page.getByRole("option", { name: "测试证券账户" }).click();

  // 选账户只解锁卡片，不再自动跳步
  await expect(page.locator(".import-mode-cards")).toBeVisible();
  await expect(page.locator(".upload-step")).toHaveCount(0);

  const aiEntry = page
    .locator(".import-mode-cards")
    .getByRole("button", { name: /AI 截图\/文本识别/ });
  await expect(aiEntry).toBeEnabled();
  await aiEntry.click();

  const dialog = page.locator(".ai-import-dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("AI 识别交易记录");
  expect(pageErrors).toEqual([]);
});
