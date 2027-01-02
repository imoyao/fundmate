import { API_ROUTE } from "./support/api-route";
import { expect, test, type Page } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 首屏「第一数字」锚点回归网（#1734 · 设计 §5 概览卡含最新价/净值 + 涨跌）。
 *
 * 钉三条不变式：
 * 1. **首屏有锚点**：基金 / 股票 / ETF / 指数 的概览卡指标带里出现主数字（hero 24）
 *    + 日涨跌 + 数据日期——此前价格埋在下方资料卡的 14px 里；
 * 2. **全页只出现一处**：下方区块（费率与费用 / 股票行情）不再复述「最新收盘 /
 *    单位净值 / 净值日期」，同一数字只出现一次（「指标唯一归属」口径）；
 * 3. **区间口径不丢**：股票行情卡的「区间涨跌 / 区间最高 / 区间最低 / 区间窗口」
 *    照旧渲染——去掉的是当日价格，不是整块行情。
 *
 * 2027-01 首屏重构：旧 `.product-detail__hero` / `.hero-quote__*`（ProductHeroQuote）
 * 已并入概览卡 `ProductIdentityCard`（`.product-detail__overview`），指标列带
 * `data-metric` 键（unit_nav / day_change / close / window_change …）。
 *
 * 接口全部 page.route 打桩，不依赖后端（docs/dev/frontend-e2e.md §7）。
 */

const FUND_SYMBOL = "023887";
const FUND_NAME = "永赢北证50成份指数发起C";
const STOCK_SYMBOL = "SH600029";
const STOCK_NAME = "南方航空";

async function stubEnums(page: Page) {
  await page.route("**/api/utils/enums/**", route =>
    route.fulfill({
      status: 200,
      json: {
        data: {
          asset_type: { fund: "基金", stock: "股票", etf: "ETF" },
          market: { CN_A: "A股" },
          venue: { OTC: "场外", EXCHANGE: "场内" }
        },
        message: "ok"
      }
    })
  );
}

async function stubPositions(page: Page) {
  await page.route("**/api/positions/**", route =>
    route.fulfill({
      status: 200,
      json: { data: [], total: 0, page: 1, per_page: 100, message: "ok" }
    })
  );
}

async function stubFundPage(page: Page) {
  await page.route(API_ROUTE, route =>
    route.fulfill({
      status: 404,
      json: { data: null, message: "e2e 未打桩", error_code: 40400 }
    })
  );
  await stubEnums(page);
  await stubPositions(page);
  await page.route("**/api/products/resolve/**", route =>
    route.fulfill({
      status: 200,
      json: {
        data: {
          symbol: FUND_SYMBOL,
          asset_type: "fund",
          market: "CN_A",
          venue: "OTC",
          display_name: FUND_NAME,
          in_watchlist: false,
          has_position: false,
          has_history: false,
          source: "catalog"
        },
        message: "ok"
      }
    })
  );
  await page.route("**/api/products/fund-profile/**", route =>
    route.fulfill({
      status: 200,
      json: {
        data: {
          fund_code: FUND_SYMBOL,
          name: FUND_NAME,
          full_name: null,
          fund_type: "指数型-股票",
          fund_variety: "股票型",
          company: "永赢基金管理有限公司",
          unit_nav: 0.8234,
          nav_date: "2026-10-09",
          prev_unit_nav: 0.8201,
          prev_nav_date: "2026-10-08",
          change_pct: 0.402,
          scale: 12.34,
          equity_position: null,
          equity_position_period: null,
          create_time: "2022-03-15",
          risk_level: 3,
          benchmark: null,
          morningstar_rating: null,
          morningstar_rating_delta: null,
          morningstar_rating_asof: null,
          managers: [],
          fee_rates: null,
          source: "天天基金"
        },
        message: "ok"
      }
    })
  );
}

async function stubStockPage(page: Page) {
  await page.route(API_ROUTE, route =>
    route.fulfill({
      status: 404,
      json: { data: null, message: "e2e 未打桩", error_code: 40400 }
    })
  );
  await stubEnums(page);
  await stubPositions(page);
  await page.route("**/api/products/resolve/**", route =>
    route.fulfill({
      status: 200,
      json: {
        data: {
          symbol: STOCK_SYMBOL,
          asset_type: "stock",
          market: "CN_A",
          venue: "EXCHANGE",
          display_name: STOCK_NAME,
          in_watchlist: false,
          has_position: false,
          has_history: false,
          source: "catalog"
        },
        message: "ok"
      }
    })
  );
  await page.route("**/api/products/stock-profile/**", route =>
    route.fulfill({
      status: 200,
      json: {
        data: {
          symbol: "600029",
          name: STOCK_NAME,
          market: "CN_A",
          asset_type: "stock",
          currency: "CNY",
          sector: "航空运输",
          window_days: 60,
          quote_date: "2026-12-18",
          close: 5.13,
          high: 5.3,
          low: 4.6,
          change_pct: 4.06,
          prev_close: 5.04,
          change_amount: 0.09,
          day_change_pct: 1.79,
          trading_days: 60,
          source: "新浪财经",
          basis: "前复权收盘价"
        },
        message: "ok"
      }
    })
  );
}

test.describe("首屏「第一数字」锚点（#1734）", () => {
  test.setTimeout(180_000);

  test("基金页：概览卡指标带给净值 + 日涨跌 + 净值日期，全页只出现一次", async ({
    context,
    baseURL,
    page
  }) => {
    await injectSupabaseSession(context, baseURL!);
    await stubFundPage(page);
    await page.goto(`/#/fund/${FUND_SYMBOL}`);

    const overview = page.locator(".product-detail__overview");
    await expect(overview).toBeVisible({ timeout: 60_000 });
    // hero 24 主数字 + 日涨跌（RiseFallText，strong 档）+ 净值日期
    const nav = overview.locator('[data-metric="unit_nav"]');
    await expect(nav.locator(".metric__value--hero")).toHaveText("0.8234");
    // 主数字保持中性墨色：涨跌色只给日涨跌（颜色语义不混线）
    await expect(nav.locator(".metric__value--hero")).not.toHaveClass(
      /is-(rise|fall)/
    );
    await expect(nav.locator(".metric__note")).toHaveText(
      "净值日期 2026-10-09"
    );
    const day = overview.locator('[data-metric="day_change"]');
    await expect(day.locator(".metric__value")).toContainText("+0.40%");
    await expect(day.locator(".rise-fall-text")).toHaveClass(/is-rise/);

    // 下方「费率与费用」不再复述净值 / 净值日期（全页只出现一处）
    const bodyText = await page.locator("body").innerText();
    expect(bodyText.split("0.8234").length - 1).toBe(1);
    expect(bodyText.split("2026-10-09").length - 1).toBe(1);
    const fundSection = page.locator(".fund-section");
    await expect(fundSection).not.toContainText("单位净值");
    await expect(fundSection).not.toContainText("净值日期");
  });

  test("股票页：概览卡给最新收盘 + 当日涨跌（额 & 幅），行情卡只留区间口径", async ({
    context,
    baseURL,
    page
  }) => {
    await injectSupabaseSession(context, baseURL!);
    await stubStockPage(page);
    await page.goto(`/#/stock/${STOCK_SYMBOL}`);

    const overview = page.locator(".product-detail__overview");
    await expect(overview).toBeVisible({ timeout: 60_000 });
    const close = overview.locator('[data-metric="close"]');
    await expect(close.locator(".metric__label")).toHaveText("最新收盘");
    await expect(close.locator(".metric__value--hero")).toHaveText("5.13");
    await expect(close.locator(".metric__note")).toHaveText(
      "行情日期 2026-12-18"
    );
    const day = overview.locator('[data-metric="day_change"]');
    await expect(day.locator(".rise-fall-text")).toContainText("+1.79%");
    await expect(day.locator(".rise-fall-text")).toHaveClass(/is-rise/);
    await expect(day.locator(".metric__note")).toHaveText("+0.09");
    // 区间口径同时上了首屏指标带（最高 / 最低 / 区间涨跌）
    await expect(
      overview.locator('[data-metric="window_change"] .rise-fall-text')
    ).toContainText("+4.06%");
    await expect(
      overview.locator('[data-metric="window_high"] .metric__value')
    ).toHaveText("5.30");
    await expect(
      overview.locator('[data-metric="window_low"] .metric__value')
    ).toHaveText("4.60");

    // 行情卡不再有「最新收盘 / 当日涨跌 / 行情日期」——它们已在首屏
    const stockSection = page.locator(".stock-section");
    await expect(stockSection).toBeVisible({ timeout: 60_000 });
    expect(await stockSection.innerText()).not.toContain("最新收盘");
    expect(await stockSection.innerText()).not.toContain("当日涨跌");
    expect(await stockSection.innerText()).not.toContain("行情日期");

    // 区间口径照旧（去掉的是当日价，不是整块行情）
    await expect(stockSection.getByText("区间涨跌")).toBeVisible();
    await expect(stockSection.getByText("+4.06%")).toBeVisible();
    await expect(stockSection.getByText("区间最高")).toBeVisible();
    await expect(stockSection.getByText("5.30")).toBeVisible();
    await expect(stockSection.getByText("区间最低")).toBeVisible();
    await expect(stockSection.getByText("4.60")).toBeVisible();
    await expect(stockSection.getByText("近 60 个交易日")).toBeVisible();

    // 全页主数字只出现一次（识别卡 hero）
    const bodyText = await page.locator("body").innerText();
    expect(bodyText.split("5.13").length - 1).toBe(1);
  });
});
