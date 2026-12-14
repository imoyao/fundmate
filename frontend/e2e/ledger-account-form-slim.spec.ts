import { API_ROUTE } from "./support/api-route";
import { expect, test, type Page } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";

/**
 * #980 批 B1 拆分回归网：账户表单（`AccountFormFields` → 三个宿主）。
 *
 * 原 587 行文件把「销售机构检索」「活期+ 远程搜索」「自动申购联动」挤在一起，
 * 拆成 `SalesInstitutionSelect` / `MoneyFundBindingFields` / `accountFormModel` 后，
 * 最容易静默坏掉的是**跨组件联动**——它们不会报错，只是字段不见了或该清空没清空：
 *
 * 1. 账户类型不是证券/基金平台时，「现金账户 / 活期+ / 自动申购」三块必须整体不渲染
 *    （v-if 从父模板挪到组件调用点，漏了就会给银行账户显示活期+）；
 * 2. 切回非渠道类型时必须清空关联值（`linkedCashId` / `feeConfig` / 活期+ / 自动申购），
 *    这条逻辑仍在父组件 `onTypeChange` 里，拆分后要确认 emit 链没断；
 * 3. 销售机构下拉默认按拼音首字母 A→Z（#2026-11-07 起），常用机构不再置顶；
 *    props 传错（比如把 institutions 传成 undefined）只会变成一个空下拉。
 */

const COMMON_INST = {
  id: 1,
  org_name: "蚂蚁（杭州）基金销售有限公司",
  display_name: "支付宝",
  pinyin_short: "zfb",
  org_type: "独立基金销售机构",
  is_common: true,
  common_sort: 1
};

const OTHER_INST = {
  id: 2,
  org_name: "华泰证券股份有限公司",
  display_name: "华泰证券",
  pinyin_short: "htzq",
  org_type: "证券公司",
  is_common: false,
  common_sort: null
};

/**
 * 打桩账户页所需接口。
 *
 * ⚠️ 路由必须锚定 host：宽 glob 会把 vite 的源码模块请求（`/src/api/ledger.ts`）
 * 一起拦掉，页面直接白屏。
 */
async function stubLedgers(page: Page): Promise<void> {
  // ⚠️ 顺序即优先级：Playwright 的 route 是**后注册先匹配**。
  // 所以从宽到窄依次注册——兜底最宽排第一，`/api/ledgers/` 的列表 stub 必须
  // 排在 sales-institutions / aggregation 之前，否则那两条具体 stub 会被它吃掉
  // （表现：机构列表为空、下拉没有选项，但不报任何错）。
  await page.route(API_ROUTE, route =>
    route.fulfill({
      status: 404,
      json: { data: null, message: "e2e 未打桩", error_code: 40400 }
    })
  );

  await page.route(new RegExp(API_ROUTE.source + "ledgers/"), route =>
    route.fulfill({ status: 200, json: { data: [], total: 0 } })
  );

  await page.route(new RegExp(API_ROUTE.source + "portfolios/"), route =>
    route.fulfill({ status: 200, json: { data: [] } })
  );

  await page.route(
    new RegExp(API_ROUTE.source + "ledgers/(fund|securities)-aggregation/"),
    route =>
      route.fulfill({
        status: 200,
        json: {
          data: {
            total_market_value_cents: 0,
            dimension: "product",
            groups: [],
            total: 0,
            page: 1,
            page_size: 18,
            total_pages: 1
          }
        }
      })
  );

  await page.route(
    new RegExp(API_ROUTE.source + "ledgers/sales-institutions/"),
    route =>
      route.fulfill({ status: 200, json: { data: [COMMON_INST, OTHER_INST] } })
  );
}

/** 打开「新增账户」对话框 */
async function openCreateDialog(page: Page) {
  await page.goto("/#/asset/ledgers");
  await page.getByRole("button", { name: /新增账户/ }).click();
  const dialog = page.locator(".el-dialog");
  await expect(dialog).toBeVisible({ timeout: 90_000 });
  return dialog;
}

/** 切换账户类型（el-select + 下拉项） */
async function pickLedgerType(page: Page, label: string) {
  const dialog = page.locator(".el-dialog");
  const typeItem = dialog
    .locator(".el-form-item")
    .filter({ hasText: "账户类型" })
    .first();
  await typeItem.locator(".el-select").click();
  await page
    .locator(".el-select-dropdown__item")
    .filter({ hasText: new RegExp(`^${label}$`) })
    .first()
    .click();
}

test.describe("账户表单拆分回归（#980 批 B1）", () => {
  test.setTimeout(180_000);

  test.beforeEach(async ({ context, baseURL }) => {
    await injectSupabaseSession(context, baseURL!);
  });

  test("银行账户：不显示现金账户 / 活期+ / 自动申购，销售机构始终在", async ({
    page
  }) => {
    await stubLedgers(page);
    const dialog = await openCreateDialog(page);

    // 账户类型默认「银行」
    await expect(dialog.getByText("账户类型")).toBeVisible();

    // 银行渠道没有这三块（拆分后 v-if 在父模板的组件调用点上）
    await expect(dialog.getByText("现金账户", { exact: true })).toHaveCount(0);
    await expect(dialog.getByText("活期+", { exact: true })).toHaveCount(0);
    await expect(dialog.getByText("自动申购", { exact: true })).toHaveCount(0);

    // 销售机构始终存在
    await expect(dialog.getByText("销售机构", { exact: true })).toBeVisible();
  });

  test("切到证券：三块出现；切回银行：三块消失（emit 链未断）", async ({
    page
  }) => {
    await stubLedgers(page);
    const dialog = await openCreateDialog(page);

    await pickLedgerType(page, "证券");

    await expect(dialog.getByText("现金账户", { exact: true })).toBeVisible();
    await expect(dialog.getByText("活期+", { exact: true })).toBeVisible();
    await expect(dialog.getByText("自动申购", { exact: true })).toBeVisible();
    // 未绑定活期+ → 开关禁用 + 说明文案走「需先绑定」分支
    // （#2026-11-07 弹窗重构把两行长提示压成一行，完整口径移到 title）
    await expect(dialog.getByText("需先绑定活期+")).toBeVisible();

    await pickLedgerType(page, "银行");

    await expect(dialog.getByText("现金账户", { exact: true })).toHaveCount(0);
    await expect(dialog.getByText("活期+", { exact: true })).toHaveCount(0);
  });

  test("销售机构下拉：拼音 A→Z 排序 + 按账户类型过滤", async ({ page }) => {
    await stubLedgers(page);
    const dialog = await openCreateDialog(page);

    const instItem = dialog
      .locator(".el-form-item")
      .filter({ hasText: "销售机构" })
      .first();
    const instInput = instItem.locator("input").first();
    const dropdownItem = (text: string) =>
      page.locator(".el-select-dropdown__item").filter({ hasText: text });

    // 默认 A→Z：桩里「支付宝」(zfb) 是 common_sort=1 的常用机构，旧口径会
    // 把它顶到第一；新口径按拼音简拼排，华泰(htzq) 必须在前。
    await instInput.click();
    await expect(
      page.locator(".el-select-dropdown__item:visible").first()
    ).toContainText("华泰证券");

    // 银行渠道：两类机构都能搜到（检索走 filter-method 三路匹配）
    await instInput.fill("华泰");
    await expect(dropdownItem("华泰证券")).toBeVisible();

    await instInput.fill("支付宝");
    await expect(dropdownItem("支付宝")).toBeVisible();

    // 关键：切到证券渠道后，独立销售机构（支付宝）必须被过滤掉
    await page.keyboard.press("Escape");
    await pickLedgerType(page, "证券");
    await instInput.fill("支付宝");
    await expect(dropdownItem("支付宝")).toHaveCount(0);
    await instInput.fill("华泰");
    await expect(dropdownItem("华泰证券")).toBeVisible();
  });

  test("确认创建：只下发 channel_category，不回退成 ledger_type", async ({
    page
  }) => {
    // 2026-11-07 P0 的前端侧回归网：后端已把派生提前到类型校验之前，
    // 前端**不得**为了绕过报错而补发 ledger_type（会写进伪类型，且四个调用方漂移）。
    await stubLedgers(page);
    const dialog = await openCreateDialog(page);

    const captured: { payload?: Record<string, unknown> } = {};
    await page.route(
      new RegExp(API_ROUTE.source + "ledgers/$"),
      async route => {
        if (route.request().method() !== "POST") return route.fallback();
        captured.payload = route.request().postDataJSON();
        return route.fulfill({
          status: 200,
          json: { data: { id: 99, name: "招商证券" }, message: "ok" }
        });
      }
    );

    const nameItem = dialog
      .locator(".el-form-item")
      .filter({ hasText: "账户名称" })
      .first();
    await nameItem.locator("input").first().fill("招商证券");
    await pickLedgerType(page, "证券");

    await dialog.getByRole("button", { name: "确认创建" }).click();
    await expect(dialog).toHaveCount(0);

    expect(captured.payload).not.toBeUndefined();
    expect(captured.payload).toMatchObject({ channel_category: "securities" });
    expect(captured.payload).not.toHaveProperty("ledger_type");
  });

  test("版式：宽度走 --dialog-width-form 令牌，短视口下 footer 常驻", async ({
    page
  }) => {
    // docs/design/account-dialog-form.md §6 的机器化判据。
    // 宽度若退回字面量（420/480/560），这条立刻红——库内已有四个弹窗四种宽度的先例。
    await page.setViewportSize({ width: 1080, height: 648 });
    await stubLedgers(page);
    const dialog = await openCreateDialog(page);
    await pickLedgerType(page, "证券");

    const box = await dialog.boundingBox();
    expect(Math.round(box!.width)).toBe(600);

    // body 可以滚动，但「取消 / 确认创建」必须在视口内——这是用户当初报障的
    // 原症状（按钮被挤出屏幕），只断言宽度不够。
    const footerBox = await dialog.locator(".el-dialog__footer").boundingBox();
    const viewport = page.viewportSize()!;
    expect(footerBox!.y).toBeGreaterThanOrEqual(0);
    expect(footerBox!.y + footerBox!.height).toBeLessThanOrEqual(
      viewport.height
    );
    await expect(
      dialog.getByRole("button", { name: "确认创建" })
    ).toBeInViewport();
  });
});
