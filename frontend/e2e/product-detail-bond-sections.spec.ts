import { API_ROUTE } from "./support/api-route";
import { expect, test, type Page } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 可转债详情页「条款与强赎」+「下修历史」回归网（#1875）。
 *
 * 这两块合入时只有单测与源码守卫（`bondSectionWiring.spec.ts` 的正则断言），
 * 而 `#1875` 复核留下两项**只能在真浏览器里验**的收尾：
 *
 * 1. 375px 下强赎徽章 `white-space: nowrap` 是否真的不折行（「13 / 15 天」
 *    被拆成两行时源码里也写着 nowrap，源码守卫看不出）；
 * 2. 下修历史表横滚时首列（股东大会日）是否真的常驻（`position: sticky` +
 *    `left: 0` 写在 scoped style 里，被 overflow 祖先吞掉时同样「代码在、行为不在」）；
 * 3. 「下修前 → 后」箭头只在有值时出现，且是 `aria-hidden` 的纯装饰。
 *
 * 接口全部 page.route 打桩，不依赖后端与 dev 库数据（docs/dev/frontend-e2e.md §7）。
 */

const SYMBOL = "113050";
const NAME = "测试转债";

const ROWS = [
  {
    shareholder_meeting_date: "2024-09-13",
    convert_price_before: 15.42,
    convert_price_after: 11.11,
    adjust_floor_price: 9.85,
    effective_date: "2024-09-20"
  },
  {
    shareholder_meeting_date: "2023-05-08",
    convert_price_before: 18.6,
    convert_price_after: 15.42,
    adjust_floor_price: 12.07,
    effective_date: "2023-05-15"
  }
];

const BOND_PROFILE = {
  name: NAME,
  stock_symbol: "SH600000",
  stock_name: "测试正股",
  price: 116.036,
  convert_price: 11.11,
  convert_value: 494.69,
  premium_rate: 63.44,
  force_redeem_price: 14.44,
  redeem_trigger_ratio: 130,
  redeem_count: 13,
  redeem_required: 15,
  redeem_status: "公告要强赎",
  redeem_clause:
    "连续三十个交易日中至少十五个交易日收盘价不低于当期转股价格的 130%，公司有权赎回。",
  rating: "A+",
  maturity_date: "2027-12-31",
  issue_size: 5,
  remain_size: 1.02,
  stock_pb: 2.15,
  ytm: -3.25,
  window_days: 60,
  basis: "前复权收盘价 / 未复权高低",
  quote: {
    quote_date: "2026-12-19",
    close: 116.036,
    high: 118.5,
    low: 112.0,
    change_pct: 1.2,
    prev_close: 114.65,
    change_amount: 1.386,
    day_change_pct: 1.21,
    trading_days: 60,
    source: "price_history"
  },
  adjust: {
    rows: ROWS,
    coverage: "with_records",
    checked_at: "2026-12-19T00:00:00Z"
  }
};

async function stubBondPage(page: Page, profile: unknown = BOND_PROFILE) {
  await page.route(API_ROUTE, route =>
    route.fulfill({
      status: 404,
      json: { data: null, message: "e2e 未打桩", error_code: 40400 }
    })
  );
  await page.route("**/api/utils/enums/**", route =>
    route.fulfill({
      status: 200,
      json: {
        data: {
          asset_type: { bond: "可转债" },
          market: { CN_A: "A股" },
          venue: { EXCHANGE: "场内" }
        },
        message: "ok"
      }
    })
  );
  await page.route(new RegExp(API_ROUTE.source + "products/resolve/"), route =>
    route.fulfill({
      status: 200,
      json: {
        data: {
          symbol: SYMBOL,
          asset_type: "bond",
          market: "CN_A",
          venue: "EXCHANGE",
          display_name: NAME,
          in_watchlist: false,
          has_position: false,
          has_history: false,
          source: "catalog"
        },
        message: "ok"
      }
    })
  );
  await page.route(
    new RegExp(API_ROUTE.source + "products/bond-profile/"),
    route =>
      route.fulfill({
        status: 200,
        json: { data: profile, message: "ok" }
      })
  );
}

test.describe("可转债详情页区块（#1875）", () => {
  test.setTimeout(120_000);

  test("375px：徽章不折行、下修表首列横滚常驻、箭头带 aria-hidden", async ({
    context,
    baseURL,
    page
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await injectSupabaseSession(context, baseURL!);
    await stubBondPage(page);
    await page.goto(`/#/bond/${SYMBOL}`);

    // 两张卡都渲染出来（门控：有数据才渲染）
    await expect(page.locator(".bond-clause")).toBeVisible({ timeout: 60_000 });
    await expect(page.locator(".bond-adjust")).toBeVisible();

    // 1. 徽章 nowrap：computed white-space 是 nowrap，且实际就是一行高
    const badge = page.locator(".bond-clause__badge").first();
    await expect(badge).toHaveText("公告要强赎 · 13 / 15 天");
    const badgeMetrics = await badge.evaluate(el => {
      const cs = getComputedStyle(el as HTMLElement);
      const rect = (el as HTMLElement).getBoundingClientRect();
      const lineHeight = parseFloat(cs.lineHeight) || 0;
      return {
        whiteSpace: cs.whiteSpace,
        height: rect.height,
        fontSize: parseFloat(cs.fontSize),
        lineHeight
      };
    });
    expect(badgeMetrics.whiteSpace).toBe("nowrap");
    // 折行的话高度会是两行（≈2×line-height）；一行高度必须 < 1.8 倍行高
    expect(badgeMetrics.height).toBeLessThan(badgeMetrics.lineHeight * 1.8);

    // 2. 下修表：窄屏下容器真的能横滚，首列 sticky 且横滚时位置不动
    const tableWrap = page.locator(".bond-adjust__table-wrap");
    const geometry = await tableWrap.evaluate(el => {
      const wrap = el as HTMLElement;
      return { scrollWidth: wrap.scrollWidth, clientWidth: wrap.clientWidth };
    });
    expect(geometry.scrollWidth).toBeGreaterThan(geometry.clientWidth);

    const firstCell = page
      .locator(".bond-adjust__table tbody tr:first-child td")
      .first();
    const stickyStyles = await firstCell.evaluate(el => {
      const cs = getComputedStyle(el as HTMLElement);
      return {
        position: cs.position,
        left: cs.left,
        background: cs.backgroundColor
      };
    });
    expect(stickyStyles.position).toBe("sticky");
    expect(stickyStyles.left).toBe("0px");
    // 不透明底：透明会让滚过的数字透在首列下面
    expect(stickyStyles.background).not.toBe("rgba(0, 0, 0, 0)");

    const before = await firstCell.boundingBox();
    const secondCell = page
      .locator(".bond-adjust__table tbody tr:first-child td")
      .nth(1);
    const secondBefore = await secondCell.boundingBox();
    await tableWrap.evaluate(el => {
      (el as HTMLElement).scrollLeft = (el as HTMLElement).scrollWidth;
    });
    const after = await firstCell.boundingBox();
    const secondAfter = await secondCell.boundingBox();
    // sticky 的横向位移 ≤ 1px（0.2px 级子像素舍入，不是滑动）
    expect(Math.abs(after!.x - before!.x)).toBeLessThan(1);
    expect(secondAfter!.x).toBeLessThan(secondBefore!.x - 20);

    // 3. 箭头：有值才出，且是 aria-hidden 装饰
    const arrows = page.locator(".bond-adjust__arrow");
    await expect(arrows).toHaveCount(ROWS.length);
    await expect(arrows.first()).toHaveText("→");
    await expect(arrows.first()).toHaveAttribute("aria-hidden", "true");
  });

  test("空态三态：确无下修不摆「—」，且不渲染表格", async ({
    context,
    baseURL,
    page
  }) => {
    await injectSupabaseSession(context, baseURL!);
    await stubBondPage(page, {
      ...BOND_PROFILE,
      adjust: { rows: [], coverage: "no_records", checked_at: null }
    });
    await page.goto(`/#/bond/${SYMBOL}`);

    const empty = page.locator(".bond-adjust__empty");
    await expect(empty).toBeVisible({ timeout: 60_000 });
    await expect(empty.locator(".bond-adjust__empty-title")).toHaveText(
      "历史无下修记录"
    );
    await expect(page.locator(".bond-adjust__table")).toHaveCount(0);
  });

  test("空态三态：未回填不是「无下修」", async ({ context, baseURL, page }) => {
    await injectSupabaseSession(context, baseURL!);
    await stubBondPage(page, {
      ...BOND_PROFILE,
      adjust: { rows: [], coverage: null, checked_at: null }
    });
    await page.goto(`/#/bond/${SYMBOL}`);

    const empty = page.locator(".bond-adjust__empty");
    await expect(empty).toBeVisible({ timeout: 60_000 });
    await expect(empty.locator(".bond-adjust__empty-title")).toHaveText(
      "下修明细待补"
    );
  });
});
