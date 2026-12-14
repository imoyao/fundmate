import { expect, test, type Page } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";
import { chooseUploadSource } from "./support/importFlow";

/**
 * #3614：缺码行的两种形态（券商给的 `UNKNOWN` 与空串）必须走同一条匹配链路。
 *
 * 旧实现的分区用 `!symbol || symbol === "UNKNOWN"` 数出 47 只，抽屉候选却只认
 * 空串 ⇒ 抽屉打开是空的，用户以为按钮没反应。这里用真机点击钉住从按钮到
 * 抽屉、再到写码与勾选恢复的完整链路；顺带量测操作区按钮尺寸是否同一档。
 */

const LEDGER = {
  id: 1,
  name: "E2E 演示账户",
  ledger_type: "stock",
  default_allocation: "longterm"
};

const base = {
  display_type: "基金",
  op_type: "buy",
  op_type_label: "买入",
  fee: 0,
  trade_date: "2026-05-11",
  account_name: "",
  ledger_id: 1,
  contract_id: "",
  is_cash_transfer: false,
  error: null,
  is_duplicate: false,
  allocation: null,
  link_group_id: null,
  trade_amount: 0,
  net_amount: 0,
  notes: "",
  source: "e2e",
  is_calculated: false
};

const fundRow = (name: string, symbol: string) => ({
  ...base,
  name,
  symbol,
  type: "fund",
  quantity: 0,
  price: 0,
  amount: 100
});

const ROWS = [
  fundRow("汇添富科技创新混合C", "UNKNOWN"),
  fundRow("汇添富科技创新混合C", "UNKNOWN"),
  fundRow("建信潜力新蓝筹股票C", ""),
  fundRow("建信潜力新蓝筹股票C", "UNKNOWN"),
  fundRow("宏利消费红利", "UNKNOWN")
];

async function openPreview(page: Page) {
  await page.route(
    url => /\/api\/ledgers\/?$/.test(url.pathname),
    route =>
      route.fulfill({ json: { data: [LEDGER], message: "ok", error_code: 0 } })
  );
  await page.route(
    url => url.pathname.includes("/api/ledgers/sales-institutions"),
    route => route.fulfill({ json: { data: [], message: "ok", error_code: 0 } })
  );
  await page.route(
    url => url.pathname.includes("/api/importers/parse"),
    route =>
      route.fulfill({
        json: {
          data: ROWS,
          total: ROWS.length,
          error_count: 0,
          duplicate_count: 0,
          cash_transfer_count: 0,
          message: "ok",
          error_code: 0
        }
      })
  );
  await page.route(
    url => url.pathname.includes("/api/funds/search/"),
    route =>
      route.fulfill({
        json: {
          data: [
            { code: "000356", name: "南方丰元信用增强债券C", type: "fund" }
          ],
          message: "ok",
          error_code: 0
        }
      })
  );

  await page.goto("/#/inventory/investment/import");
  await page.locator(".account-select").click();
  await page
    .locator(".el-select-dropdown:visible .el-select-dropdown__item", {
      hasText: LEDGER.name
    })
    .first()
    .click();
  await chooseUploadSource(page);
  await page.locator(".golden-upload input[type=file]").setInputFiles({
    name: "funds.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("交易日期,证券代码,金额\n2026-05-11,UNKNOWN,100\n")
  });
  await page.locator(".step3-container").waitFor({ timeout: 30_000 });
  await page.locator('.ov-chip[data-category="fix"] .ov-chip-btn').click();
}

test.describe("匹配产品代码抽屉（#3614）", () => {
  test.setTimeout(180_000);

  test.beforeEach(async ({ context, baseURL }) => {
    await injectSupabaseSession(context, baseURL!);
  });

  test("UNKNOWN 行能进入抽屉、选中后写码并回到可导入态", async ({ page }) => {
    await openPreview(page);
    const panel = page.locator("[data-fix-panel]");
    const section = panel.locator('.bf-section[data-section="missingCode"]');
    await expect(section).toContainText("5 条");

    // 操作区尺寸同一档：面板内所有 el-button 均为 small（24px）
    const heights = await panel
      .locator(".el-button")
      .evaluateAll(nodes =>
        nodes.map(n => Math.round(n.getBoundingClientRect().height))
      );
    expect(heights.length).toBeGreaterThan(3);
    expect(new Set(heights)).toEqual(new Set([24]));
    // 一个分区只留一个主按钮，避免「匹配置信度」与「手工填码」互相抢焦点
    await expect(section.locator(".el-button--primary")).toHaveCount(1);

    await section.getByRole("button", { name: /匹配产品代码/ }).click();

    const drawer = page.locator(".el-drawer:visible").first();
    await expect(drawer).toBeVisible();
    await expect(drawer.locator(".match-card")).toHaveCount(3);
    await expect(drawer.locator(".match-card").first()).toContainText(
      "汇添富科技创新混合C"
    );
    await expect(drawer.locator(".match-card").first()).toContainText(
      "2 条记录"
    );

    const input = drawer.locator(".el-select input").first();
    await input.fill("000356");
    await page
      .locator(".el-select-dropdown:visible .el-select-dropdown__item")
      .first()
      .click();

    // 绑定成功后该基金退出「缺码清单」：抽屉从 3 张卡降到 2 张
    await expect(drawer.locator(".match-card")).toHaveCount(2);
    // 补码后立即回到可导入态：已选 2 条、其余 3 条仍需处理（净值回填失败也不能拖住这一步）
    await expect(
      page.locator(".action-summary .summary-primary")
    ).toContainText("已选择 2 条");
    await expect(page.locator(".ov-chip[data-category='fix']")).toContainText(
      "3"
    );
  });

  /**
   * #3624：抽屉开关曾是「只读 visible prop + 转发 update:modelValue」，父级只绑
   * `:visible`、没人接事件 ⇒ 抽屉自己关了，父级 showMatchDrawer 仍为 true；
   * 再点按钮赋的还是 true，值没变化不触发更新，抽屉永远打不开。
   *
   * 真机连开三次钉住「关掉还能再开」；再匹配一只后关掉，面板本身不能被一起收走
   * （旧实现 onMatchComplete 里无条件 `showFixPanel = false`，关掉抽屉就没了入口）。
   * 注意：匹配后剩余问题行降到 10 以下时面板会按 §4 判据切成「逐条修正」，
   * 批量分区不再渲染——所以重开断言放在匹配之前，匹配后只断言面板仍在。
   */
  test("关闭抽屉后能再次打开，匹配后修正面板不被一起收走", async ({ page }) => {
    await openPreview(page);
    const panel = page.locator("[data-fix-panel]");
    const openBtn = panel
      .locator('.bf-section[data-section="missingCode"]')
      .getByRole("button", { name: /匹配产品代码/ });
    const drawerVisible = page.locator(".el-drawer:visible");
    const closeDrawer = async () =>
      await page.locator(".el-drawer__close-btn").first().click();

    // 1) 第一次打开
    await openBtn.click();
    await expect(drawerVisible).toHaveCount(1);

    // 2) 关掉再点：必须重新打开（旧实现从这一步起就彻底失效）
    await closeDrawer();
    await expect(drawerVisible).toHaveCount(0);
    await openBtn.click();
    await expect(drawerVisible).toHaveCount(1);
    await expect(drawerVisible.locator(".match-card")).toHaveCount(3);

    // 3) 第三次往返，确认不是偶发
    await closeDrawer();
    await expect(drawerVisible).toHaveCount(0);
    await openBtn.click();
    await expect(drawerVisible).toHaveCount(1);

    // 4) 补一只后关掉抽屉：修正面板本身仍在（补码中途不该被收起）
    const input = drawerVisible.locator(".el-select input").first();
    await input.fill("000356");
    await page
      .locator(".el-select-dropdown:visible .el-select-dropdown__item")
      .first()
      .click();
    await expect(drawerVisible.locator(".match-card")).toHaveCount(2);
    await closeDrawer();
    await expect(drawerVisible).toHaveCount(0);
    await expect(panel).toBeVisible();
  });

  /**
   * #3624 第二半：草稿落盘曾是 30s 轮询，补完 47 只产品立刻关页 = 这次匹配白做。
   * 断言「匹配后 1.5s 内 savedAt 已变化且行内 symbol 已写入」。
   */
  test("匹配后草稿立即落盘，不等 30s 轮询", async ({ page }) => {
    await openPreview(page);

    const readDraft = async () =>
      await page.evaluate(async () => {
        // localForage 落 IndexedDB（库名随应用实例，故按 key 找而不是写死库名）
        const dbs = await indexedDB.databases();
        for (const info of dbs) {
          const db = await new Promise<IDBDatabase>((res, rej) => {
            const r = indexedDB.open(info.name!);
            r.onsuccess = () => res(r.result);
            r.onerror = () => rej(r.error);
          });
          for (const storeName of Array.from(db.objectStoreNames)) {
            const rec = await new Promise<
              { data?: Record<string, unknown> } | undefined
            >(res => {
              const rq = db
                .transaction(storeName, "readonly")
                .objectStore(storeName)
                .get("recon-draft:C");
              rq.onsuccess = () => res(rq.result);
            });
            if (rec?.data) {
              db.close();
              return {
                savedAt: rec.data.savedAt as string,
                rows: (
                  (rec.data.rows ?? []) as {
                    name?: string;
                    symbol?: string;
                  }[]
                ).map(r => ({ name: r.name ?? "", symbol: r.symbol ?? "" }))
              };
            }
          }
          db.close();
        }
        return null;
      });

    await page
      .locator("[data-fix-panel]")
      .getByRole("button", { name: /匹配产品代码/ })
      .click();
    const drawer = page.locator(".el-drawer:visible");
    const input = drawer.locator(".el-select input").first();
    await input.fill("000356");
    await page
      .locator(".el-select-dropdown:visible .el-select-dropdown__item")
      .first()
      .click();

    const matched = "汇添富科技创新混合C";
    const sameFund = (rows: { name: string; symbol: string }[]) =>
      rows.filter(r => r.name === matched).map(r => r.symbol);

    // 30s 轮询来不及：1.5s 内必须已经写盘，且这只产品的行已换成新码
    await expect
      .poll(async () => sameFund((await readDraft())?.rows ?? []), {
        timeout: 1500
      })
      .toEqual(["000356", "000356"]);

    const after = await readDraft();
    expect(after).not.toBeNull();
    // 落盘时间就是刚才这一下（不是上一个 30s tick 的旧快照）
    expect(Date.now() - Date.parse(after!.savedAt)).toBeLessThan(10_000);
    // 未匹配的产品仍保持缺码：这次只写了自己那只，没有连带改坏别人
    expect(
      after!.rows
        .filter(r => r.name !== matched)
        .every(r => r.symbol === "" || r.symbol === "UNKNOWN")
    ).toBe(true);
  });
});
