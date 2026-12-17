import { expect, test } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 基金经理详情页重设计（2026-12-17，方案 v5 路径 A）回归网。
 *
 * 钉住四件「看代码像改好了、真跑可能没改」的事：
 * 1. **去重**：姓名在整张经理卡里只出现一次；「最佳回报」数值只出现一次；
 *    基金名只在任职基金列表出现，重仓区标题不再重复它。
 * 2. **风格标签上移**：风格胶囊渲染在指标条之前（头部），且重仓区不再有第二份。
 * 3. **问一问他**：头部按钮点击后落到 `/agent/chat`，query 带 from=manager、
 *    name=经理名；输入框预填经理语义问题（任职回报/回撤），不带 MGR_ 哈希。
 * 4. **双向联动**：经理页基金名 → 基金详情路由；基金详情经理名 → 经理页路由；
 *    且两处都不再渲染「代表作」徽标（is_classic 真实数据零标记，假绿）。
 *
 * 接口全部 page.route 打桩（docs/dev/frontend-e2e.md §7），不依赖后端。
 * 反向验证：
 * - 恢复 Identity 里删掉的「{{name}} 的现任基金最佳回报」文案 → 去重用例红；
 * - 把风格胶囊移回 ManagerHoldings → 上移用例红；
 * - 把 from 改回 watchlist → 问一问他用例红；
 * - 去掉基金详情的经理 RouterLink → 反向跳转用例红。
 */

const MGR_CODE = "717c44d674bf";
const MGR_SYMBOL = `MGR_${MGR_CODE.toUpperCase()}`;
const MGR_NAME = "董辰";
const FUND_CODE = "005827";
const FUND_NAME = "易方达蓝筹精选混合";
const BEST_RETURN = "+297.54%";

const profileData = {
  mgr_code: MGR_CODE,
  name: MGR_NAME,
  company: "华泰柏瑞基金",
  company_full_name: "华泰柏瑞基金管理有限公司",
  company_scale: 3200,
  mgr_type: "fund_manager",
  appointment_date: "2016-06-01",
  sum_scale: 258.64,
  best_return: 297.54,
  avatar_url: null,
  tenure_display: {
    years: 9.8,
    text: "9 年又 292 天",
    basis: "em_days_derived",
    raw: 3580,
    start_date: "2016-06-01",
    as_of: "2026-09-24"
  },
  scale_display: { text: "258.64", value: 258.64, unit: "亿元", basis: "" },
  best_return_display: { text: BEST_RETURN, value: 297.54, basis: "" },
  fund_count: 1,
  active_fund_count: 1,
  funds: [
    {
      fund_code: FUND_CODE,
      name: FUND_NAME,
      is_classic: false,
      start_date: "2020-07-29",
      end_date: null,
      is_active: true,
      tenure_display: {
        years: 6.2,
        text: "6 年又 62 天",
        basis: "em_days_derived",
        raw: 2264,
        start_date: "2020-07-29",
        as_of: "2026-09-24"
      }
    }
  ]
};

const holdingsData = {
  fund_code: FUND_CODE,
  fund_name: FUND_NAME,
  report_period: "2026Q2",
  report_date: "2026-06-30",
  basis: "top10",
  basis_label: "季报前十大",
  total_ratio: 62.5,
  rows: [
    {
      rank: 1,
      stock_code: "600519",
      stock_name: "贵州茅台",
      ratio: 9.8,
      market_value: 1000
    },
    {
      rank: 2,
      stock_code: "000858",
      stock_name: "五粮液",
      ratio: 8.1,
      market_value: 900
    }
  ],
  style_labels: [
    {
      dim: "concentration",
      key: "concentration_high",
      label: "持仓高集中",
      basis: "前十大占净值 62.5%"
    }
  ]
};

const fundProfileData = {
  fund_code: FUND_CODE,
  name: FUND_NAME,
  full_name: FUND_NAME,
  fund_type: "混合型-偏股",
  fund_variety: "混合型",
  company: "易方达基金管理有限公司",
  unit_nav: 2.5,
  nav_date: "2026-09-24",
  prev_unit_nav: 2.48,
  prev_nav_date: "2026-09-23",
  change_pct: 0.8,
  scale: 300,
  create_time: "2018-09-05",
  risk_level: 4,
  benchmark: "沪深300指数收益率*60%",
  morningstar_rating: 5,
  morningstar_rating_delta: 0,
  morningstar_rating_asof: "2026-09-30",
  managers: [
    {
      mgr_code: MGR_CODE,
      name: MGR_NAME,
      company: "华泰柏瑞基金管理有限公司",
      appointment_date: "2020-07-29",
      is_classic: false
    }
  ],
  fee_rates: { fund_code: FUND_CODE, currency: "CNY", purchase: [], redeem: [] }
};

/** 打桩：resolve 按 symbol 判经理/基金；其余端点各自返回契约形状 */
async function stubApi(page: import("@playwright/test").Page) {
  await page.route("**/api/products/resolve/**", route => {
    const isMgr = route.request().url().includes(MGR_SYMBOL);
    return route.fulfill({
      status: 200,
      json: {
        data: {
          symbol: isMgr ? MGR_SYMBOL : FUND_CODE,
          asset_type: isMgr ? "manager" : "fund",
          market: null,
          venue: null,
          display_name: isMgr ? MGR_NAME : FUND_NAME,
          in_watchlist: false,
          has_position: false,
          source: "search"
        },
        message: "ok"
      }
    });
  });
  await page.route("**/api/products/manager-profile/**", route =>
    route.fulfill({ status: 200, json: { data: profileData, message: "ok" } })
  );
  await page.route("**/api/products/manager-holdings/**", route =>
    route.fulfill({ status: 200, json: { data: holdingsData, message: "ok" } })
  );
  await page.route("**/api/products/fund-profile/**", route =>
    route.fulfill({
      status: 200,
      json: { data: fundProfileData, message: "ok" }
    })
  );
  await page.route("**/api/products/trend/**", route =>
    route.fulfill({
      status: 200,
      json: {
        data: { kind: "", values: [], dates: [], source: "", basis: "" },
        message: "ok"
      }
    })
  );
  // 注意：不要在此注册 /api/ 兜底路由。Playwright 后注册者优先，
  // 兜底会抢走上面所有专属桩（实测 manager 区块整块不渲染）。
  // 夹具已在 context 层拦外部行情 JSONP；未打桩的自家端点 404 由前端 catch，不冒泡。
}

test.describe("基金经理详情页重设计（方案 v5 路径 A）", () => {
  test.setTimeout(180_000);

  test.beforeEach(async ({ context, baseURL, page }) => {
    await injectSupabaseSession(context, baseURL!);
    await stubApi(page);
  });

  test("去重：姓名/最佳回报各一次，基金名不在重仓区重复", async ({ page }) => {
    await page.goto(`/#/manager/${MGR_SYMBOL}`);
    const card = page.locator(".mgr-section");
    await expect(card).toBeVisible({ timeout: 60_000 });
    await expect(page.locator(".mgr-section__name")).toHaveText(MGR_NAME);

    // 姓名只在身份行出现一次（旧版「{name} 的现任基金最佳回报」文案已删）
    expect(await card.getByText(MGR_NAME, { exact: true }).count()).toBe(1);
    // 最佳回报数值只出现一次（旧版指标卡 + 文案各一次）
    expect(await card.getByText(BEST_RETURN, { exact: true }).count()).toBe(1);
    // 基金名只在任职基金列表出现；重仓区标题不再带基金名
    await expect(page.locator(".mgr-section__holdings h4")).toHaveText(
      "前十大重仓"
    );
    const holdingsText = await page
      .locator(".mgr-section__holdings")
      .innerText();
    expect(holdingsText).not.toContain(FUND_NAME);
  });

  test("风格标签上移到头部，重仓区无第二份；代表作 badge 不显示", async ({
    page
  }) => {
    await page.goto(`/#/manager/${MGR_SYMBOL}`);
    await expect(page.locator(".mgr-section__styles")).toBeVisible();
    await expect(page.locator(".mgr-section__style-badge")).toHaveCount(1);

    const stylesTop = await page
      .locator(".mgr-section__styles")
      .evaluate(e => e.getBoundingClientRect().top);
    const metricsTop = await page
      .locator(".mgr-section__metrics")
      .evaluate(e => e.getBoundingClientRect().top);
    expect(stylesTop).toBeLessThan(metricsTop);

    // 风格标签只有头部一份，重仓区不再渲染第二份
    await expect(
      page.locator(".mgr-section__holdings .mgr-section__style-badge")
    ).toHaveCount(0);
    // 代表作徽标是假绿（is_classic 真实数据零标记），不渲染
    await expect(
      page.locator(".mgr-section__badge", { hasText: "代表作" })
    ).toHaveCount(0);
  });

  test("问一问他：点头部按钮 → AgentChat，from=manager + 预填经理语义", async ({
    page
  }) => {
    await page.goto(`/#/manager/${MGR_SYMBOL}`);
    const ask = page.locator(".mgr-section__ask");
    await expect(ask).toBeVisible();
    await ask.click();
    await expect(page).toHaveURL(/#\/agent\/chat\?/);

    const url = page.url();
    expect(url).toContain("from=manager");
    expect(decodeURIComponent(url)).toContain(MGR_NAME);
    expect(url).not.toContain("MGR_"); // MGR_ 命名空间前缀不进 query（symbol 用裸码）

    // 接收端预填：任职回报语义，不含 MGR_ 哈希
    const input = page.locator("textarea").first();
    await expect(input).toBeVisible();
    const prefill = await input.inputValue();
    expect(prefill).toContain(MGR_NAME);
    expect(prefill).toContain("任职回报");
    expect(prefill).not.toContain("MGR_");
  });

  test("双向跳转：经理页基金名→基金详情，基金页经理名→经理页", async ({
    page
  }) => {
    // 正向：经理页基金名 → 基金详情
    await page.goto(`/#/manager/${MGR_SYMBOL}`);
    await page.locator(".mgr-section__fund-link").first().click();
    await expect(page).toHaveURL(new RegExp(`/#/fund/${FUND_CODE}`));

    // 反向：基金详情页经理名 → 经理页
    await page.goto(`/#/fund/${FUND_CODE}`);
    await page.locator(".fund-section__manager-link").first().click();
    // mgr_code 是库内裸码（小写），经理页 URL 用 MGR_ 前缀；路由大小写不敏感，
    // 断言按大小写归一，避免把「非功能性大小写差异」写成假红。
    await expect(page).toHaveURL(new RegExp(`/#/manager/${MGR_SYMBOL}`, "i"));

    // 两处都不渲染「代表作」徽标（假绿）
    await expect(
      page.locator(".mgr-section__badge", { hasText: "代表作" })
    ).toHaveCount(0);
  });
});
