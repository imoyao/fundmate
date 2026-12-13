import { API_ROUTE } from "./support/api-route";
import { expect, test, type Page } from "./fixtures/test";

import { injectSupabaseSession } from "./support/session";

/**
 * 「卖出时机」指标卡与口径浮层（2026-12-10 重设计，设计文档 §5 判据 4~6）。
 *
 * 三条历史教训钉在这里：
 *
 * 1. **错位判据（判据 4）**：旧实现的解释用 `flex: 1 1 100%` 参与布局流，
 *    点 "?" 后同行后续项与下方内容整体下移（真机实证）。新实现是 Teleport
 *    浮层——点击前后，相邻元素的 `boundingClientRect.top` 必须逐像素不变。
 * 2. **带符号负金额不上屏（判据 6）**：`total_early_exit_cost` 是带符号契约
 *    字段（桩里 -1240.5），但页面只允许出现「躲过下跌 / 少赚」双正数 + 方向词。
 * 3. **未捕获异常**由 `./fixtures/test` 的 auto fixture 统一断言。
 */

const STRATEGIES = [
  {
    code: "trend_following",
    name: "趋势跟踪",
    family: "timing",
    summary: "",
    discipline: "",
    params: {},
    required_data: ["nav"]
  }
];

const SIGNALS = {
  "000300": [
    {
      strategy_code: "trend_following",
      symbol: "000300",
      action: "hold",
      state: "holding",
      reason: "站上快线",
      metrics: {},
      as_of: "2026-11-28",
      state_since: null
    }
  ]
} as const;

const SUMMARY = {
  symbol_count: 1,
  total_early_exit_cost: -353571.36,
  early_exit_split: {
    dodge_amount: 435871.36,
    dodge_count: 14,
    gain_amount: 82300,
    gain_count: 3,
    window_end: "2026-12-10"
  },
  avg_hold_days: 128.4,
  avg_chase_buy_ratio: 33.3,
  dominant_style: "trend",
  dominant_label: "趋势交易",
  actual_vs_hold: {
    actual_return_pct: -12.36,
    hold_to_end_pct: -35.59,
    diff_pct: 23.23,
    sample: {
      trade_count: 522,
      symbol_count: 71,
      buy_cost: 1130389.62,
      end_value: 990729.7,
      window_end: "2026-12-10"
    }
  }
};

async function stubApi(page: Page): Promise<void> {
  await page.route(API_ROUTE, async route => {
    const path = new URL(route.request().url()).pathname;
    const json = (data: unknown) =>
      route.fulfill({ json: { data, message: "ok", error_code: 0 } });
    if (path === "/api/strategy/engine/strategies/") return json(STRATEGIES);
    if (path === "/api/strategy/engine/behavior/")
      return json({
        family_id: 1,
        profiles: [
          {
            symbol: "000300",
            name: "沪深300",
            trade_count: 17,
            avg_hold_days: 128.4,
            chase_buy_ratio: 33.3,
            profitable_sell_ratio: 41.2,
            early_exit_cost: -353571.36,
            early_exit_dodge_amount: 435871.36,
            early_exit_dodge_count: 14,
            early_exit_gain_amount: 82300,
            early_exit_gain_count: 3,
            classified_as: "trend",
            classified_label: "趋势交易",
            evidence: {}
          }
        ],
        summary: SUMMARY
      });
    if (path === "/api/strategy/engine/diagnosis/")
      return json({
        family_id: 1,
        holding_count: 1,
        items: [
          {
            symbol: "000300",
            name: "沪深300",
            asset_type: "fund",
            sample_size: 260,
            as_of: "2026-11-28",
            data_sufficient: true,
            signals: SIGNALS["000300"]
          }
        ]
      });
    if (path === "/api/strategy/engine/reminders/refresh/")
      return json({ created: 0, allocation_created: 0, signal_created: 0 });
    if (path === "/api/strategy/allocation/")
      return json({
        total_value_cents: 0,
        threshold_pct: 5,
        configured_count: 0,
        target_sum_pct: 0,
        items: [],
        breached_count: 0
      });
    if (path === "/api/portfolios/") return json([]);
    return json([]);
  });
}

const overview = (page: Page) => page.locator(".overview-bar");
const sellCard = (page: Page) => page.locator(".overview-card--wide");
const firstRow = (page: Page) => page.locator(".diagnosis-card__item").first();
const sellToggle = (page: Page) =>
  // 限定总览卡：逐标的行有同名「卖出时机」? 按钮（严格模式会撞多匹配）
  sellCard(page).getByRole("button", { name: "查看「卖出时机」的口径说明" });

async function openPage(page: Page) {
  await page.goto("/#/asset/strategies", { waitUntil: "commit" });
  await expect(sellCard(page)).toBeVisible({ timeout: 150_000 });
}

test.describe.configure({ mode: "serial" });

test.describe("卖出时机卡与口径浮层（2026-12-10 重设计）", () => {
  test.beforeEach(async ({ context, baseURL }) => {
    await injectSupabaseSession(context, baseURL!);
  });

  test("双桶方向词 + 净效果 + 基准日，且带符号负金额不上屏", async ({
    page
  }) => {
    test.setTimeout(240_000);
    await stubApi(page);
    await openPage(page);

    await expect(sellCard(page)).toContainText("躲过下跌 ¥43.6 万（14 笔）");
    await expect(sellCard(page)).toContainText("少赚 ¥82,300（3 笔）");
    await expect(sellCard(page)).toContainText("净效果：整体少亏 ¥35.4 万");
    await expect(sellCard(page)).toContainText("基准日 2026-12-10 净值");
    await expect(sellCard(page)).toContainText("共 17 笔已配对卖出");
    // 契约字段 total_early_exit_cost = -1240.5 形态的裸负数不得出现在总览卡上
    await expect(overview(page)).not.toContainText("-353571.36");
    await expect(overview(page)).not.toContainText("-1240.5");
  });

  test("点击 ? 后相邻元素 rect.top 逐像素不变（错位修复判据）", async ({
    page
  }) => {
    test.setTimeout(240_000);
    await stubApi(page);
    await openPage(page);

    const before = await firstRow(page).evaluate(
      el => el.getBoundingClientRect().top
    );
    await sellToggle(page).click();
    await expect(page.locator(".metric-popover")).toBeVisible();
    const after = await firstRow(page).evaluate(
      el => el.getBoundingClientRect().top
    );
    expect(after, "浮层展开不得推挤任何布局内容").toBeCloseTo(before, 6);
  });

  test("Escape / 点击浮层外 / 滚动三条关闭通道", async ({ page }) => {
    test.setTimeout(240_000);
    await stubApi(page);
    await openPage(page);

    const popover = page.locator(".metric-popover");

    // Escape
    await sellToggle(page).click();
    await expect(popover).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(popover).toHaveCount(0);

    // 点击浮层外
    await sellToggle(page).click();
    await expect(popover).toBeVisible();
    await firstRow(page).click({ position: { x: 4, y: 4 } });
    await expect(popover).toHaveCount(0);

    // 滚动即关：向诊断列表（overflow-y: auto 的真实滚动容器）派发 scroll，
    // window 上的 capture 监听必须捕获到子容器的滚动（单页主体未必可滚，wheel 不可靠）
    await sellToggle(page).click();
    await expect(popover).toBeVisible();
    await page.evaluate(() =>
      document
        .querySelector(".diagnosis-card__list")
        ?.dispatchEvent(new Event("scroll"))
    );
    await expect(popover).toHaveCount(0);
  });

  test("同页第二个 ? 打开时，先开的浮层自动关闭（单例互斥）", async ({
    page
  }) => {
    test.setTimeout(240_000);
    await stubApi(page);
    await openPage(page);

    const holdToggle = overview(page).getByRole("button", {
      name: "查看「平均拿了几天」的口径说明"
    });
    const popovers = page.locator(".metric-popover");

    await sellToggle(page).click();
    await expect(popovers).toHaveCount(1);
    await holdToggle.first().click();
    await expect(popovers).toHaveCount(1);
    // 卖出时机的浮层已关，现在开着的是「平均拿了几天」的
    await expect(popovers).toContainText("天数取平均");
  });
});
