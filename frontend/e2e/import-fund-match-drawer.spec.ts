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
  // 抽屉走的是聚合搜索（#3625 起候选里带份额类别，A/C 类必须能分清）
  await page.route(
    url => url.pathname.includes("/api/search/assets/"),
    route =>
      route.fulfill({
        json: {
          data: [
            {
              code: "000356",
              name: "南方丰元信用增强债券C",
              asset_type: "fund",
              market: "OTC",
              venue: "OTC"
            },
            {
              code: "000357",
              name: "南方丰元信用增强债券A",
              asset_type: "fund",
              market: "OTC",
              venue: "OTC"
            }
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

/**
 * 读草稿里每一行的 symbol（草稿落 IndexedDB，localStorage 读不到）。
 *
 * 只在需要判定「行上到底写了什么」时用：抽屉卡片态可以骗人（渲染缓存），
 * 草稿是真正会带进导入的数据。
 */
async function readDraftRows(page: Page) {
  return await page.evaluate(async () => {
    const dbs = await indexedDB.databases();
    for (const info of dbs) {
      const db = await new Promise<IDBDatabase>((res, rej) => {
        const r = indexedDB.open(info.name!);
        r.onsuccess = () => res(r.result);
        r.onerror = () => rej(r.error);
      });
      for (const storeName of Array.from(db.objectStoreNames)) {
        const rec = await new Promise<
          | {
              data?: {
                savedAt?: string;
                rows?: { name?: string; symbol?: string }[];
              };
            }
          | undefined
        >(res => {
          const rq = db
            .transaction(storeName, "readonly")
            .objectStore(storeName)
            .get("recon-draft:C");
          rq.onsuccess = () => res(rq.result);
        });
        if (rec?.data?.rows) {
          db.close();
          return rec.data.rows.map(r => ({
            name: r.name ?? "",
            symbol: r.symbol ?? ""
          }));
        }
      }
      db.close();
    }
    return null;
  });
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

    // #3625：绑定后卡片**必须留在原位**（3 张不变）。它已经不在缺码清单里了，
    // 一旦从这里消失就再没有入口改回来——A/C 类点错只能删草稿重来。
    await expect(drawer.locator(".match-card")).toHaveCount(3);
    await expect(drawer.locator(".match-card").first()).toContainText(
      "已应用 2 条"
    );
    await expect(
      drawer
        .locator(".match-card")
        .first()
        .getByRole("button", { name: "撤回" })
    ).toBeVisible();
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
    await expect(drawerVisible.locator(".match-card")).toHaveCount(3);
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

  /**
   * #3625：A/C 类名称只差最后一个字，点错是必然会发生的事。
   *
   * 旧实现里产品一补上码就从缺码清单消失，卡片跟着消失——「清除选择」那段
   * UI 永远渲染不到，点错只能删草稿重来。这条用例钉住三件事：
   * 1. 候选里份额类别有标记（A/C 可分）；
   * 2. 「换一个」能选到另一类；
   * 3. 撤回回到**最初**（UNKNOWN），不是回到上一个错选的码。
   */
  test("点错 A/C 类能换一个，撤回回到最初而不是回到上一个", async ({
    page
  }) => {
    await openPreview(page);
    await page
      .locator("[data-fix-panel]")
      .getByRole("button", { name: /匹配产品代码/ })
      .click();

    const drawer = page.locator(".el-drawer:visible").first();
    const card = drawer.locator(".match-card").first();
    const select = card.locator(".el-select input");
    const pick = async (code: string) => {
      await select.fill(code);
      await page
        .locator(".el-select-dropdown:visible .el-select-dropdown__item")
        .filter({ hasText: code })
        .first()
        .click();
      await expect(card).toContainText(code);
    };

    // 1) 候选带份额类别：同名前缀的 A/C 两只能分辨
    await select.fill("南方丰元");
    const options = page.locator(
      ".el-select-dropdown:visible .el-select-dropdown__item"
    );
    await expect(options).toHaveCount(2);
    await expect(options.nth(0)).toContainText("C类");
    await expect(options.nth(1)).toContainText("A类");

    // 2) 先选 C（000356），再用「换一个」改成 A（000357）
    await pick("000356");
    await card.getByRole("button", { name: "换一个" }).click();
    await expect(card.locator(".el-select")).toBeVisible();
    await pick("000357");
    await expect(card).toContainText("南方丰元信用增强债券A");

    // 行上的码确实换成了 A 类
    await expect
      .poll(
        async () =>
          (await readDraftRows(page))
            ?.filter(r => r.name === "汇添富科技创新混合C")
            .map(r => r.symbol),
        { timeout: 5000 }
      )
      .toEqual(["000357", "000357"]);

    // 3) 撤回：回到 UNKNOWN（匹配前的原值），不是回到刚才的 000356
    await card.getByRole("button", { name: "撤回" }).click();
    await expect(card.locator(".el-select")).toBeVisible();
    await expect(card).not.toContainText("000357");
    await expect
      .poll(
        async () =>
          (await readDraftRows(page))
            ?.filter(r => r.name === "汇添富科技创新混合C")
            .map(r => r.symbol),
        { timeout: 5000 }
      )
      .toEqual(["UNKNOWN", "UNKNOWN"]);
  });

  /**
   * #3625 第二半：一批缺码里总有搜不到的（银行理财 / 养老产品不在公募名录），
   * 一次补不完是常态。旧实现在 `applyMatch` 末尾和 `watch(allMatched)` 里各挂了
   * 一个 800ms 自动关闭——而且因为匹配后产品立刻从 `missingFundNames` 消失，
   * 那句话每次匹配后都成立，等于「补一只就关」。
   */
  test("补一只不自动关抽屉，一批补不完也能随时回来", async ({ page }) => {
    await openPreview(page);
    await page
      .locator("[data-fix-panel]")
      .getByRole("button", { name: /匹配产品代码/ })
      .click();

    const drawer = page.locator(".el-drawer:visible");
    const firstCard = drawer.locator(".match-card").first();
    await firstCard.locator(".el-select input").fill("000356");
    await page
      .locator(".el-select-dropdown:visible .el-select-dropdown__item")
      .first()
      .click();
    await expect(firstCard).toContainText("撤回");

    // 旧实现的 800ms 自动关闭若还在，这里就关掉了
    await page.waitForTimeout(1600);
    await expect(page.locator(".el-drawer:visible")).toHaveCount(1);
    await expect(drawer.locator(".match-footer")).toContainText("未匹配");

    // 补完剩下的两只，抽屉仍在（用户自己点「完成」才关）
    for (const index of [1, 2]) {
      const card = drawer.locator(".match-card").nth(index);
      await card.locator(".el-select input").fill("000356");
      await page
        .locator(".el-select-dropdown:visible .el-select-dropdown__item")
        .first()
        .click();
      await expect(card).toContainText("撤回");
    }
    await page.waitForTimeout(1200);
    await expect(page.locator(".el-drawer:visible")).toHaveCount(1);
    await expect(drawer.locator(".match-footer")).toContainText("已全部匹配");

    // 用户主动关
    await drawer.getByRole("button", { name: "完成" }).click();
    await expect(page.locator(".el-drawer:visible")).toHaveCount(0);
  });

  /**
   * #3625 第三半：**有的产品根本搜不到**（银行理财 / 养老保障 / 私募不在公募名录），
   * 补码不可能靠搜索走完。旧实现里这类行只有「不会被导入」这一条出路，用户要么
   * 放弃这批数据、要么导入后逐条手改。
   *
   * 这条用例钉住手填出口的四件事：
   * 1. 搜过 0 条时既给提示、也给入口（不是只告诉用户「没辙」）；
   * 2. `UNKNOWN` 这类占位值被挡（填它等于没填，缺码判据仍成立）；
   * 3. 合法码写入行并显示「手填」标记（区别于名录匹配）；
   * 4. 撤回回到补码前的原值，不是清成空串。
   */
  test("搜不到的产品可手填代码：挡住 UNKNOWN、写入后能撤回", async ({
    page
  }) => {
    await openPreview(page);
    // 只让「宏利消费红利」这一次搜索返回 0 条（聚合搜索按 q 传关键字）
    await page.route(
      url =>
        url.pathname.includes("/api/search/assets/") &&
        (url.searchParams.get("q") ?? "").includes("宏利"),
      route =>
        route.fulfill({
          json: { data: [], message: "ok", error_code: 0 }
        })
    );

    await page
      .locator("[data-fix-panel]")
      .getByRole("button", { name: /匹配产品代码/ })
      .click();
    const drawer = page.locator(".el-drawer:visible").first();
    const card = drawer.locator(".match-card").last();
    await expect(card).toContainText("宏利消费红利");

    // 1) 搜一次确认 0 条 ⇒ 提示出现，同时手填入口就在下面（不是二选一）
    await card.locator(".el-select input").fill("宏利");
    await expect(card.locator(".match-no-result")).toContainText("未搜到");
    const manualEntry = card.getByRole("button", { name: /手动填代码/ });
    await expect(manualEntry).toBeVisible();

    // 2) UNKNOWN 被挡：这是券商解析失败的占位值，写进去仍算缺码
    await manualEntry.click();
    const manualInput = card.locator(".match-input input");
    await manualInput.fill("UNKNOWN");
    await card.getByRole("button", { name: "填入" }).click();
    await expect(
      page.locator(".el-message--warning", { hasText: "不是有效代码" })
    ).toHaveCount(1);
    await expect(manualInput).toBeVisible();
    await expect(card).not.toContainText("已应用");

    // 3) 合法码：手填值写入行，卡片标「手填」而不是冒充名录匹配
    await manualInput.fill("C10ABCDEF");
    await manualInput.press("Enter");
    await expect(card).toContainText("已应用 1 条");
    await expect(
      card.locator(".match-opt-class", { hasText: "手填" })
    ).toHaveCount(1);
    await expect
      .poll(
        async () =>
          (await readDraftRows(page))
            ?.filter(r => r.name === "宏利消费红利")
            .map(r => r.symbol),
        { timeout: 5000 }
      )
      .toEqual(["C10ABCDEF"]);

    // 4) 换一个：手填记录回到手填态并预置原码（不是切回搜索、也不是清空）
    await card.getByRole("button", { name: "换一个" }).click();
    await expect(card.locator(".match-input input")).toHaveValue("C10ABCDEF");
    await card.getByRole("button", { name: "取消" }).click();
    await expect(card).toContainText("已应用 1 条");

    // 5) 撤回：回到 UNKNOWN（补码前的原值），不是空串
    await card.getByRole("button", { name: "撤回" }).click();
    await expect(card.locator(".el-select")).toBeVisible();
    await expect(card).not.toContainText("C10ABCDEF");
    await expect
      .poll(
        async () =>
          (await readDraftRows(page))
            ?.filter(r => r.name === "宏利消费红利")
            .map(r => r.symbol),
        { timeout: 5000 }
      )
      .toEqual(["UNKNOWN"]);
  });
});
