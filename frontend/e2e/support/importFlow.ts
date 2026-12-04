import { expect, type Page } from "@playwright/test";

/**
 * 选完账户后显式点「上传交易文件」进入上传步。
 *
 * 向导不再在账户 @change 时自动跳步；所有从上传步开始的 e2e 都要先走这一步，
 * 否则会停在第 0 步数据来源页。断言目标步可见，避免卡片接线错了还继续跑。
 */
export async function chooseUploadSource(page: Page): Promise<void> {
  await page
    .locator(".import-mode-cards")
    .getByRole("button", { name: "上传交易文件" })
    .click();
  await expect(page.locator(".upload-step")).toBeVisible();
}
