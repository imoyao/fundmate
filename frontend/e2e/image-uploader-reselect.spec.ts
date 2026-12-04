import { expect, test, type Page } from "@playwright/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 回归网：ImageUploader 选中图片后应只保留「重新选择」，且真的能换成第二张。
 *
 * 原实现同时渲染 el-upload 与预览条：① 已选图仍提示「点击选择」，状态与交互不一致；
 * ② `clearFile()` 只清父组件 v-model，没清 el-upload 内部 fileList，而 `:limit="1"`
 * 会据内部列表拒绝第二次选择 —— 「重新选择」看起来能点，实际换不了图。
 *
 * 两条用例分别钉住这两件事，避免第一条修好后第二条被误判为已覆盖。
 */
const IMPORT_URL = "/?e2e=1#/inventory/investment/import";
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==",
  "base64"
);

const LEDGER = {
  id: 7,
  name: "测试证券账户",
  ledger_type: "stock",
  created_at: "2026-09-01T00:00:00Z",
  last_used_at: null
};

async function openAiDialog(page: Page) {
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

  await page.goto(IMPORT_URL, { waitUntil: "commit" });
  await page.locator(".account-select").click();
  await page.getByRole("option", { name: "测试证券账户" }).click();
  // 本 worktree 基于 dev（AI 入口补在上传步的改动尚未合并），按旧流程退回第 0 步
  await page
    .locator(".import-steps")
    .getByRole("button", { name: "选择导入账户" })
    .click();
  await page
    .locator(".import-mode-cards")
    .getByRole("button", { name: /AI 截图\/文本识别/ })
    .click();
  const dialog = page.locator(".ai-import-dialog");
  await expect(dialog).toBeVisible();
  return dialog;
}

test("选中图片后上传区不再可点，只保留重新选择", async ({
  page,
  context,
  baseURL
}) => {
  test.setTimeout(180_000);
  await injectSupabaseSession(context, baseURL!);
  const dialog = await openAiDialog(page);
  const uploader = dialog.locator(".image-uploader__upload");

  await expect(uploader).toBeVisible();
  await uploader.locator("input[type=file]").setInputFiles({
    name: "first.png",
    mimeType: "image/png",
    buffer: PNG
  });

  await expect(dialog.locator(".image-uploader__preview-name")).toHaveText(
    "first.png"
  );
  await expect(uploader).toBeHidden();
  await expect(dialog.getByRole("button", { name: "重新选择" })).toBeVisible();
  // 提示不随上传区一起消失：已选图后 Ctrl+V 仍可替换，用户得看得到这句话
  await expect(dialog.locator(".image-uploader__tip")).toContainText(
    "Ctrl+V 粘贴截图"
  );
});

test("点重新选择后能真的换成第二张图", async ({ page, context, baseURL }) => {
  test.setTimeout(180_000);
  await injectSupabaseSession(context, baseURL!);
  const dialog = await openAiDialog(page);
  const input = dialog.locator(".image-uploader__upload input[type=file]");

  await input.setInputFiles({
    name: "first.png",
    mimeType: "image/png",
    buffer: PNG
  });
  await expect(dialog.locator(".image-uploader__preview-name")).toHaveText(
    "first.png"
  );

  await dialog.getByRole("button", { name: "重新选择" }).click();
  await expect(dialog.locator(".image-uploader__upload")).toBeVisible();
  await input.setInputFiles({
    name: "second.png",
    mimeType: "image/png",
    buffer: PNG
  });

  await expect(dialog.locator(".image-uploader__preview-name")).toHaveText(
    "second.png"
  );
});
