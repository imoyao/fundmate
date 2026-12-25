import { expect, test } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 经理页「在管基金同质性」矩阵重构 + 口径说明归位（2026-12-25）。
 *
 * 用真实库马牧青名下 5 只基金（含 2 组 A/C 份额）的后端契约形状打桩，
 * 验证：
 * 1. 矩阵轴显示基金中文名，不再露 6 位代码；
 * 2. 同基金 A/C 份额不出现在矩阵中（由后端 share_class_groups 声明）；
 * 3. 矩阵 / 列表双视图切换可用，样本不足标 † 且 title 给出共同交易日；
 * 4. 规模/滚动 α/净流入口径在表头 ⓘ 悬停可见，表格下方不再常驻脚注；
 * 5. 全程无 pageerror。
 */
const MGR_CODE = "7dcb1c43141b";
const MGR_SYMBOL = `MGR_${MGR_CODE.toUpperCase()}`;
const MGR_NAME = "马牧青";

const deepData = {
  mgr_code: MGR_CODE,
  name: MGR_NAME,
  company: "建信基金",
  algo_version: "v3",
  as_of: "2026-12-24",
  window: { start: "2023-12-25", end: "2026-12-24", years: 3 },
  subject: {
    fund_code: "004683",
    fund_name: "建信高端医疗股票A",
    is_representative: true
  },
  cap_tier: { available: false, reason: "暂无持仓披露" },
  attribution: { available: false, reason: "缺指数腿" },
  quadrants: { available: false, reason: "缺指数腿" },
  correlation: {
    available: true,
    window: { start: "2025-12-25", end: "2026-12-25" },
    codes: ["000547", "004683", "008923"],
    funds: [
      { code: "000547", name: "建信健康民生混合A" },
      { code: "004683", name: "建信高端医疗股票A" },
      { code: "008923", name: "建信医疗健康行业股票A" }
    ],
    pairs: [
      {
        a: "000547",
        b: "004683",
        corr: 0.65,
        days: 120,
        sample_short: true
      },
      {
        a: "000547",
        b: "008923",
        corr: 0.59,
        days: 300,
        sample_short: false
      },
      {
        a: "004683",
        b: "008923",
        corr: 0.81,
        days: 300,
        sample_short: false
      }
    ],
    insufficient: [],
    min_sample_days: 250,
    truncated_funds: 0,
    share_class_groups: [
      {
        base_name: "建信高端医疗股票",
        kept_code: "004683",
        kept_share: "A",
        excluded_codes: ["016352"],
        company_id: 19
      },
      {
        base_name: "建信医疗健康行业股票",
        kept_code: "008923",
        kept_share: "A",
        excluded_codes: ["008924"],
        company_id: 19
      }
    ],
    basis:
      "近 1 年累计净值日收益两两 Pearson 相关；同一基金不同份额（A/C 等）不互相比对"
  },
  drawdown: { available: false, reason: "净值点不足" },
  scale: { available: false, reason: "暂无历史" },
  scale_trend: {
    available: true,
    points: [
      {
        report_date: "2026-09-30",
        net_assets: 12.34,
        total_shares: 5.2,
        net_flow_shares: 0.2,
        net_flow_pct: 3.8,
        rolling_alpha_annual: 4.2
      },
      {
        report_date: "2026-06-30",
        net_assets: 11.1,
        total_shares: 5.0,
        net_flow_shares: -0.1,
        net_flow_pct: -2.0,
        rolling_alpha_annual: 2.1
      }
    ],
    alpha_available: true,
    reason: null,
    basis:
      "规模=季报期末净资产（亿元）；滚动 α=截至报告期最近 252 个交易日三因子回归年化截距；净流入=期间申购−赎回，分母为上期末总份额"
  },
  holdings: { available: false, reason: "暂无持仓披露" },
  conclusion: {
    tier: "observe",
    label: "继续观察",
    summary: "证据有限",
    satisfied: 1,
    available_count: 2,
    total_count: 4,
    coverage_note: "2/4",
    rules: []
  },
  review_conditions: { available: false },
  legs: {
    key: "default",
    label: "默认",
    note: "默认口径",
    caliber_version: "v1"
  },
  legs_options: [],
  factor_codes: {},
  cached: false
};

async function stubApi(page: import("@playwright/test").Page) {
  await page.route("**/api/products/resolve/**", route =>
    route.fulfill({
      status: 200,
      json: {
        data: {
          symbol: MGR_SYMBOL,
          asset_type: "manager",
          market: null,
          venue: null,
          display_name: MGR_NAME,
          in_watchlist: false,
          has_position: false,
          has_history: false,
          source: "search"
        },
        message: "ok"
      }
    })
  );
  await page.route("**/api/products/manager-profile/**", route =>
    route.fulfill({
      status: 200,
      json: {
        data: {
          mgr_code: MGR_CODE,
          name: MGR_NAME,
          company: "建信基金",
          mgr_type: "fund_manager",
          funds: [],
          fund_count: 0
        },
        message: "ok"
      }
    })
  );
  await page.route("**/api/products/manager-deep-analysis/**", route =>
    route.fulfill({ status: 200, json: { data: deepData, message: "ok" } })
  );
  await page.route("**/api/products/manager-say-do/**", route =>
    route.fulfill({
      status: 200,
      json: {
        data: { available: false, reason: "暂无季报明细" },
        message: "ok"
      }
    })
  );
}

test.describe("经理页在管基金同质性 UX", () => {
  test.setTimeout(180_000);

  test.beforeEach(async ({ context, baseURL, page }) => {
    await injectSupabaseSession(context, baseURL!);
    await stubApi(page);
  });

  test("矩阵显示基金名、A/C 已排除、口径在表头悬停", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", e => errors.push(e.message));

    await page.goto(`/#/manager/${MGR_SYMBOL}`);
    const corr = page.locator(".dcorr");
    await expect(corr).toBeVisible({ timeout: 60_000 });

    // 矩阵轴是基金中文名，不露 6 位代码
    await expect(corr.locator("thead")).toContainText("建信健康民生混合A");
    await expect(corr.locator("tbody")).toContainText("建信高端医疗股票A");
    await expect(corr).not.toContainText("016352");
    await expect(corr).not.toContainText("008924");
    await expect(corr).toContainText("已排除 2 组同基金份额");

    // 样本不足用 † 标注，title 给出共同交易日
    const shortCell = corr.locator("td[title*='共同交易日 120 天']").first();
    await expect(shortCell).toContainText("0.65†");

    // 切换到列表视图
    await corr.getByRole("tab", { name: "列表" }).click();
    await expect(corr.locator(".dcorr__list")).toContainText(
      "建信医疗健康行业股票A"
    );

    // 规模稀释表的口径不在表格下方常驻；在表头 ⓘ 悬停可见
    const trend = page.locator(".dstrend");
    await expect(trend.locator(".dstrend__note")).toHaveCount(0);
    await expect(trend).not.toContainText("净流入=期间申购−赎回");
    await trend
      .locator("th", { hasText: "份额净流入" })
      .locator(".basis-tip__icon")
      .hover();
    await expect(page.getByRole("tooltip")).toContainText("分母为上期末总份额");

    expect(errors).toEqual([]);
  });
});
