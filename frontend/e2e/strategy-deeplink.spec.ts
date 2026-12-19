import { API_ROUTE } from "./support/api-route";
import { expect, test, type Page } from "./fixtures/test";

import { injectSupabaseSession } from "./support/session";

/**
 * 策略提醒 → 策略配置页的深链（#3557 / #3558）。
 *
 * 三条接线，缺一条用户就还是「点不进去」：
 * 1. **点消息会跳**：策略类消息的落地页是 `/asset/strategies?symbol=&strategy=`，
 *    不是「只标已读」；
 * 2. **落地页认这两个参数**：策略筛到该策略、滚动并高亮该行，
 *    且页面上写明「这是被提醒筛过的」——否则用户会以为信号变少了（PRD §6.2）；
 * 3. **已读条目点第二次仍然跳**：`is_read` 只该短路「重复打已读接口」，
 *    不该短路跳转（#3558 的原始症状）。
 *
 * 断言的都是「请求参数 + 渲染结果 / URL」，不测样式值。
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
  },
  {
    code: "swing",
    name: "波段交易",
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
      action: "sell",
      state: "cleared",
      reason: "净值跌破慢线，趋势结束",
      metrics: { nav: 1.1234, ma20: 1.2, ma60: 1.1567 },
      as_of: "2026-12-09",
      state_since: "2026-12-09"
    },
    {
      strategy_code: "swing",
      symbol: "000300",
      action: "hold",
      state: "holding",
      reason: "站上快线",
      metrics: {},
      as_of: "2026-12-09",
      state_since: null
    }
  ],
  "110020": [
    {
      strategy_code: "swing",
      symbol: "110020",
      action: "hold",
      state: "holding",
      reason: "站上快线",
      metrics: {},
      as_of: "2026-12-09",
      state_since: "2026-11-25"
    }
  ]
} as const;

const SUMMARY = {
  symbol_count: 2,
  total_early_exit_cost: 0,
  avg_hold_days: 120,
  avg_chase_buy_ratio: 0,
  dominant_style: "trend",
  dominant_label: "趋势交易",
  actual_vs_hold: {
    actual_return_pct: 0,
    hold_to_end_pct: 0,
    diff_pct: 0,
    sample: {
      trade_count: 0,
      symbol_count: 0,
      buy_cost: 0,
      end_value: 0,
      window_end: "2026-12-09"
    }
  }
};

/**
 * 一条**已读**的策略消息。
 *
 * 用已读而不是未读：`#3558` 的症状恰好发生在已读之后——先点一次消红点，
 * 想回页面核对时再点就毫无反应。桩若给未读，这条用例就绕过了要修的路径。
 */
const NOTIFICATION = {
  id: 9001,
  level: "P1",
  category: "strategy",
  title: "趋势跟踪：沪深300 跌破长期线",
  body: "按 2026-12-09 的净值 1.1234（60 日线 1.1567），沪深300（000300）在「趋势跟踪」规则下由「跌破短期线、长期线上方」变为「跌破长期线」——净值跌破 60 日线，该规则认定原趋势结束。这是规则按阈值算出的状态变化，不是买卖建议。",
  source_type: "strategy_signal",
  source_key: "000300:trend_following",
  is_read: true,
  created_at: "2026-12-09T22:45:00",
  read_at: "2026-12-10T08:00:00",
  // 四要素由后端按 message_specs 派生下发（notifications-ia.md §3.2）：
  // 前端不认识业务类别，桩必须给出真实的 action_path，否则点消息不会跳。
  kind: "fyi",
  action_label: "去策略配置",
  action_path: "/asset/strategies?symbol=000300&strategy=trend_following",
  collapse_count: 1,
  expired: false
};

interface StubHandle {
  /** 每次诊断请求里后端能收到的 `strategy` 参数（repeat 参数下 getAll 才是真实视角） */
  strategyParams: string[][];
}

function itemsFor(codes: string[]) {
  return (
    Object.entries(SIGNALS)
      .map(([symbol, signals]) => ({
        symbol,
        name: symbol === "000300" ? "沪深300" : "易方达中小盘",
        asset_type: "fund",
        sample_size: 260,
        as_of: "2026-12-09",
        data_sufficient: true,
        signals: codes.length
          ? signals.filter(signal => codes.includes(signal.strategy_code))
          : signals
      }))
      // 与真实后端同形：某标的在选中策略下没有信号 ⇒ 整行不返回（PRD 6.4）。
      // 桩若留着信号为空的壳，用例会「通过」在一个真实环境根本不存在的形态上。
      .filter(item => item.signals.length > 0)
  );
}

async function stubApi(page: Page): Promise<StubHandle> {
  const handle: StubHandle = { strategyParams: [] };

  await page.route(API_ROUTE, async route => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    const json = (data: unknown) =>
      route.fulfill({ json: { data, message: "ok", error_code: 0 } });

    if (path === "/api/notifications/") {
      return json({
        items: [NOTIFICATION],
        total: 1,
        unread_count: 0,
        counts: { todo: 0, fyi: 0, archive: 1 },
        banner: null
      });
    }
    if (path === "/api/notifications/unread-count/")
      return json({ unread_count: 0 });
    if (path === "/api/strategy/engine/strategies/") return json(STRATEGIES);
    if (path === "/api/strategy/engine/behavior/")
      return json({ family_id: 1, profiles: [], summary: SUMMARY });
    if (path === "/api/strategy/engine/diagnosis/") {
      const codes = url.searchParams.getAll("strategy");
      handle.strategyParams.push(codes);
      return json({ family_id: 1, holding_count: 2, items: itemsFor(codes) });
    }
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

  return handle;
}

const card = (page: Page) => page.locator(".diagnosis-card");
const rows = (page: Page) => page.locator(".diagnosis-card__item");
const focusBar = (page: Page) => page.locator(".diagnosis-card__focus");

test.describe.configure({ mode: "serial" });

test.describe("策略提醒深链（#3557 / #3558）", () => {
  test.beforeEach(async ({ context, baseURL }) => {
    await injectSupabaseSession(context, baseURL!);
  });

  test("带 symbol + strategy 打开：只显示该策略、高亮该行、且明写来源", async ({
    page
  }) => {
    test.setTimeout(240_000);
    const stub = await stubApi(page);
    await page.goto(
      "/#/asset/strategies?symbol=000300&strategy=trend_following",
      {
        waitUntil: "commit"
      }
    );

    await expect(card(page)).toBeVisible({ timeout: 150_000 });
    // 110020 只有「波段交易」信号 ⇒ 按 trend_following 筛完只剩沪深300 一行。
    // 用「行数变少」证明筛选真的生效，而不是碰巧把两行都渲染出来。
    await expect(rows(page)).toHaveCount(1);
    // 被定位的那一行有高亮标记（类名是 e2e 锚点，不随样式改动变化）
    await expect(
      page.locator(
        ".diagnosis-card__item.is-highlighted .diagnosis-card__symbol"
      )
    ).toHaveText("000300");
    // 提示条必须写出「这是被提醒筛过的」——否则用户以为信号变少
    await expect(focusBar(page)).toContainText("只显示「趋势跟踪」");
    await expect(focusBar(page)).toContainText("来自提醒");
    // 首屏就带 code 请求（不是先全量再筛一次）
    expect(stub.strategyParams[0]).toEqual(["trend_following"]);
  });

  test("点「查看全部」：提示条消失、列表回全量", async ({ page }) => {
    test.setTimeout(240_000);
    const stub = await stubApi(page);
    await page.goto(
      "/#/asset/strategies?symbol=000300&strategy=trend_following",
      {
        waitUntil: "commit"
      }
    );
    await expect(focusBar(page)).toBeVisible({ timeout: 150_000 });

    await focusBar(page).getByRole("button", { name: "查看全部" }).click();

    await expect(focusBar(page)).toBeHidden();
    await expect(rows(page)).toHaveCount(2);
    // 地址栏也清干净了：刷新后不该又落回被筛过的视图
    await expect(page).toHaveURL(/#\/asset\/strategies$/);
    // 恢复全量的那一次请求不带 strategy
    await expect
      .poll(() => stub.strategyParams.at(-1)?.length ?? -1, { timeout: 60_000 })
      .toBe(0);
  });

  test("已读消息点第二次仍然跳转（#3558 的原始症状）", async ({ page }) => {
    test.setTimeout(240_000);
    await stubApi(page);
    await page.goto("/#/asset/strategies", { waitUntil: "commit" });
    await expect(card(page)).toBeVisible({ timeout: 150_000 });

    // 打开铃铛 → 切到「归档」段 → 点那条**已读**消息。
    // #3783：四层信息架构（0ad4de81）后已读的 fyi 消息落「归档」段，浮层首屏
    // 仍默认「待办 / 提醒」——所以必须先切段，否则在「提醒」段里找不到这条。
    await page.locator(".dropdown-badge").click();
    await page.getByRole("tab", { name: /归档/ }).click();
    // 定位用 `data-testid`（#3783 一并加的稳定锚点），不再依赖会随样式重构的类名。
    const notice = page.locator('[data-testid="notice-entry"]').first();
    await expect(notice).toBeVisible({ timeout: 60_000 });
    await notice.click();

    // 已读不该短路跳转：URL 应带上深链参数，页面随之聚焦
    await expect(page).toHaveURL(/symbol=000300/, { timeout: 60_000 });
    await expect(page).toHaveURL(/strategy=trend_following/);
    await expect(focusBar(page)).toContainText("来自提醒");
  });
});
