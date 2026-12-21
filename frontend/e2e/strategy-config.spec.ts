import { expect, test, type Page } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 「策略配置」页回归网（2026-11-30 自「策略分析」正名并换内容）。
 *
 * 这页最容易静默坏掉的三件事：
 *
 * 1. **作用域真的传到了接口**：切到组合档时 `GET /api/strategy/allocation/` 必须带
 *    `portfolio_id`。少了它，页面照样渲染、数字照样有——只是显示的是家庭档的数，
 *    用户会拿它当组合的目标（#2595 形态，页面层根本看不出来）。
 * 2. **诊断卡的家庭级口径写在卡外**：`useStrategyDiagnosis` 不吃作用域，
 *    若那句话被删掉，切到组合档时用户会以为信号是「这个组合的」。
 * 3. **目标配比卡仍是三态齐全的**：加载 / 失败 / 数据；失败态不许渲染 0，
 *    否则「取不到」会被读成「没有偏离」。
 */

const PORTFOLIOS = [{ id: 7, name: "养老组合" }];

const ALLOCATION = {
  total_value_cents: 2_000_000,
  threshold_pct: 5,
  configured_count: 2,
  target_sum_pct: 80,
  breached_count: 1,
  items: [
    {
      symbol: "000300",
      name: "沪深300",
      asset_type: "fund",
      market_value_cents: 1_200_000,
      weight_pct: 60,
      target_pct: 40,
      deviation_pct: 20,
      breached: true
    },
    {
      symbol: "110020",
      name: "债基",
      asset_type: "fund",
      market_value_cents: 800_000,
      weight_pct: 40,
      target_pct: 40,
      deviation_pct: 0,
      breached: false
    }
  ]
};

/**
 * 按 **pathname** 匹配而不是整条 URL 的正则：作用域参数挂在 query 上，
 * 用 `...allocation\/$` 这类正则会在 `?portfolio_id=7` 时失配、落到兜底 404，
 * 让「作用域没传」和「桩写错了」看起来一模一样。
 */
const path = (target: string) => (url: URL) => url.pathname === target;

/** 打桩：配比（记录 portfolio_id + PUT 载荷）+ 引擎三接口空结果 + 组合清单 */
async function stub(page: Page): Promise<{
  scopeParams: () => (string | null)[];
  savedPayloads: Array<{
    items: Array<{ symbol: string; target_weight: number }>;
  }>;
}> {
  const scopeParams: (string | null)[] = [];
  const savedPayloads: Array<{
    items: Array<{ symbol: string; target_weight: number }>;
  }> = [];

  // 兜底先注册（Playwright 后注册者优先，故下面各条会覆盖它）
  await page.route(
    path => path.pathname.startsWith("/api/"),
    route =>
      route.fulfill({
        status: 404,
        json: { data: null, message: "e2e 未打桩", error_code: 40400 }
      })
  );

  await page.route(path("/api/strategy/allocation/"), route => {
    const request = route.request();
    if (request.method() === "PUT") {
      const body = request.postDataJSON() as {
        items: Array<{ symbol: string; target_weight: number }>;
      };
      savedPayloads.push(body);
      const items = ALLOCATION.items.map(item => {
        const saved = body.items.find(row => row.symbol === item.symbol);
        const target = saved ? saved.target_weight : null;
        return {
          ...item,
          target_pct: target,
          deviation_pct:
            target === null
              ? null
              : Number((item.weight_pct - target).toFixed(2))
        };
      });
      return route.fulfill({
        status: 200,
        json: {
          data: {
            ...ALLOCATION,
            items,
            configured_count: body.items.length,
            target_sum_pct: body.items.reduce(
              (sum, row) => sum + row.target_weight,
              0
            )
          },
          message: "ok"
        }
      });
    }
    scopeParams.push(new URL(request.url()).searchParams.get("portfolio_id"));
    return route.fulfill({
      status: 200,
      json: { data: ALLOCATION, message: "ok" }
    });
  });

  await page.route(path("/api/portfolios/"), route =>
    route.fulfill({ status: 200, json: { data: PORTFOLIOS, message: "ok" } })
  );

  await page.route(path("/api/strategy/engine/strategies/"), route =>
    route.fulfill({ status: 200, json: { data: [], message: "ok" } })
  );
  await page.route(path("/api/strategy/engine/diagnosis/"), route =>
    route.fulfill({ status: 200, json: { data: { items: [] }, message: "ok" } })
  );
  await page.route(path("/api/strategy/engine/behavior/"), route =>
    route.fulfill({ status: 200, json: { data: null, message: "ok" } })
  );

  return { scopeParams: () => scopeParams, savedPayloads };
}

async function openPage(page: Page) {
  await page.goto("/#/asset/strategies");
  await expect(page.getByRole("heading", { name: "策略配置" })).toBeVisible({
    timeout: 90_000
  });
}

test.describe("策略配置", () => {
  test.setTimeout(180_000);

  test.beforeEach(async ({ context, baseURL }) => {
    await injectSupabaseSession(context, baseURL!);
  });

  test("首屏：家庭档取数、两行配比、诊断口径写明家庭级", async ({ page }) => {
    const stubState = await stub(page);
    await openPage(page);

    // 首屏是家庭档：请求里**没有** portfolio_id（不是空串、不是 0）
    await expect.poll(() => stubState.scopeParams().length).toBeGreaterThan(0);
    expect(stubState.scopeParams()[0]).toBeNull();

    // 两个标的各一行（列头也带「目标」，故只断言标的代码与名称）
    await expect(page.getByText("沪深300", { exact: false })).toBeVisible();
    await expect(page.getByText("债基", { exact: false })).toBeVisible();

    // 标的名可点进产品详情页（只读态）：品类来自后端 asset_type，不靠前端猜
    await expect(
      page.locator(".allocation-card__link").first()
    ).toHaveAttribute("href", "#/fund/000300");

    // 诊断的家庭级口径必须常驻在卡外：切档时它会成为唯一的提示
    await expect(page.getByText("家庭级", { exact: false })).toBeVisible();

    // 无组合时不该出现作用域选择器（只有「家庭（默认）」一项的下拉是空控件）
    // 这里组合清单返回 1 条，故选择器应当出现
    await expect(page.locator(".strategy-scope")).toBeVisible();
  });

  test("切到组合档：请求带 portfolio_id", async ({ page }) => {
    const stubState = await stub(page);
    await openPage(page);

    await page.locator(".strategy-scope__select").click();
    await page
      .locator(".el-select-dropdown__item")
      .filter({ hasText: "养老组合" })
      .click();

    await expect
      .poll(() => stubState.scopeParams().some(p => p === "7"), {
        timeout: 15_000
      })
      .toBe(true);

    // 切档后必须真的把新数据渲染出来：只发请求不换数据＝切了个寂寞
    await expect(page.locator(".strategy-scope__select")).toContainText(
      "养老组合"
    );
    await expect(page.getByText("沪深300", { exact: false })).toBeVisible();
    await expect(page.getByText("目标配比加载失败")).toHaveCount(0);
  });

  test("批量设置：按当前市值归一后写回编辑态，保存提交对应目标", async ({
    page
  }) => {
    const stubState = await stub(page);
    await openPage(page);

    await page.getByRole("button", { name: "编辑", exact: true }).click();
    await page.getByRole("button", { name: "批量设置" }).click();

    const dialog = page
      .locator(".el-dialog")
      .filter({ hasText: "批量设置目标配比" });
    await expect(dialog).toBeVisible();
    // 默认全选 + 等权：合计 100%
    await expect(dialog.locator(".bad-preview__sum")).toContainText("100");

    await dialog.getByRole("tab", { name: "按市值归一" }).click();
    await dialog.getByRole("button", { name: /应用到配比/ }).click();
    await expect(dialog).toBeHidden();

    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect.poll(() => stubState.savedPayloads.length).toBe(1);
    expect(stubState.savedPayloads[0].items).toEqual([
      { symbol: "000300", target_weight: 60 },
      { symbol: "110020", target_weight: 40 }
    ]);
  });
});
