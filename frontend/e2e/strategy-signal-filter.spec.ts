import { API_ROUTE } from "./support/api-route";
import { expect, test, type Page } from "./fixtures/test";

import { injectSupabaseSession } from "./support/session";

/**
 * 策略诊断：策略筛选 / 状态筛选 / 四态 / 竞态（#2225 P1，PRD §6 与验收 9~12）。
 *
 * 断言全是「请求参数 + 渲染结果」，不测样式值。三条刻意覆盖的接线：
 *
 * 1. **重复 query 参数真的出网了**：全局 `paramsSerializer` 用 `qs` 默认的
 *    `arrayFormat: 'indices'`（`strategy[0]=a`），后端 `getlist('strategy')` 会一个都收不到
 *    **且不报错**。这里数的是后端视角能收到的 `getAll("strategy")`。
 * 2. **状态筛选是纯本地**：切档前后 `diagnosis` 请求数不变；
 *    总览横条的四个数值**逐字不变**（它恒为全量口径）。
 * 3. **「筛选后无匹配」≠「还没有持仓」**：两种文案不得互相串用。
 *
 * 竞态（旧响应后到不得覆盖）的确定性断言在单测
 * `__tests__/useStrategyConfig.spec.ts`（可控的乱序 resolve）；这里只补一条
 * 「连点之后列表与最后一次勾选一致」的端到端护栏。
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
      action: "reduce",
      state: "reducing",
      reason: "净值跌破快线",
      metrics: {},
      as_of: "2026-11-28",
      state_since: "2026-11-28"
    },
    {
      strategy_code: "swing",
      symbol: "000300",
      action: "hold",
      state: "holding",
      reason: "站上快线",
      metrics: {},
      as_of: "2026-11-28",
      state_since: null
    }
  ],
  "110020": [
    {
      strategy_code: "trend_following",
      symbol: "110020",
      action: "hold",
      state: "holding",
      reason: "站上快线",
      metrics: {},
      as_of: "2026-11-28",
      state_since: "2026-11-25"
    }
  ]
} as const;

/**
 * 行为画像总览：按后端 `account_actual_vs_hold` 的**真实形状**打桩。
 *
 * 这里曾经写成 `actual_vs_hold: -1.8`（裸数字），于是用例全绿、真机却因
 * `dict.toFixed is not a function` 整卡停渲染（2026-12-07）。桩必须比真实契约
 * 更严格，不能比它更干净。
 */
const SUMMARY = {
  symbol_count: 2,
  total_early_exit_cost: -1240.5,
  // 2026-12-10 契约：躲过/少赚双桶恒正 + 基准日（桩必须比真实契约更严格）
  early_exit_split: {
    dodge_amount: 435871.36,
    dodge_count: 14,
    gain_amount: 82300,
    gain_count: 3,
    window_end: "2026-12-04"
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
      window_end: "2026-12-04"
    }
  }
};

interface StubHandle {
  /** 每次诊断请求里后端能收到的 `strategy` 参数（repeat 参数下 getAll 才是真实视角） */
  strategyParams: string[][];
  /** 诊断请求次数（用于验证「状态筛选不发请求」） */
  diagnosisCalls: number;
}

function itemsFor(codes: string[]) {
  return Object.entries(SIGNALS).map(([symbol, signals]) => ({
    symbol,
    name: symbol === "000300" ? "沪深300" : "易方达中小盘",
    asset_type: "fund",
    sample_size: 260,
    as_of: "2026-11-28",
    data_sufficient: true,
    signals: codes.length
      ? signals.filter(signal => codes.includes(signal.strategy_code))
      : signals
  }));
}

async function stubApi(page: Page): Promise<StubHandle> {
  const handle: StubHandle = { strategyParams: [], diagnosisCalls: 0 };

  await page.route(API_ROUTE, async route => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    const json = (data: unknown) =>
      route.fulfill({ json: { data, message: "ok", error_code: 0 } });

    if (path === "/api/strategy/engine/strategies/") return json(STRATEGIES);
    if (path === "/api/strategy/engine/behavior/")
      return json({ family_id: 1, profiles: [], summary: SUMMARY });
    if (path === "/api/strategy/engine/diagnosis/") {
      handle.diagnosisCalls += 1;
      // 后端视角：`request.args.getlist('strategy')` 等价于 searchParams.getAll
      const codes = url.searchParams.getAll("strategy");
      handle.strategyParams.push(codes);
      return json({ family_id: 1, holding_count: 2, items: itemsFor(codes) });
    }
    if (path === "/api/strategy/engine/reminders/refresh/")
      return json({ created: 2, allocation_created: 1, signal_created: 1 });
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
const filterBar = (page: Page) => page.locator(".filter-bar");
const overview = (page: Page) => page.locator(".overview-bar");
const rows = (page: Page) => page.locator(".diagnosis-card__item");

async function openPage(page: Page) {
  await page.goto("/#/asset/strategies", { waitUntil: "commit" });
  await expect(filterBar(page)).toBeVisible({ timeout: 150_000 });
}

/** 打开策略下拉并点一个选项（el-select multiple：点已选中项 = 取消勾选） */
async function toggleStrategy(page: Page, name: string) {
  await filterBar(page).locator(".el-select__wrapper").click();
  await page
    .locator(".el-select-dropdown__item", { hasText: name })
    .first()
    .click();
  await page.keyboard.press("Escape");
}

test.describe.configure({ mode: "serial" });

/**
 * 未捕获异常的断言已统一到 `./fixtures/test` 的 auto fixture——本文件不再自己
 * 挂 pageerror 监听。历史教训：模板抛错时 Vue 只 warn、DOM 冻结在出错那一步，
 * 内容断言若也停在那儿就会「恰好通过」（#3467）。夹具对每个用例无条件生效，
 * 新写的用例不需要记得加监听。
 */
test.describe("策略诊断：筛选与四态（#2225 P1）", () => {
  test.beforeEach(async ({ context, baseURL }) => {
    await injectSupabaseSession(context, baseURL!);
  });

  test("首屏只请求一次诊断，且不传 strategy（默认全选）", async ({ page }) => {
    test.setTimeout(240_000);
    const stub = await stubApi(page);
    await openPage(page);

    await expect(rows(page)).toHaveCount(2);
    await expect(overview(page)).toContainText("+23.23 个百分点");
    await expect(
      rows(page).filter({ hasText: "000300" }).locator(".diagnosis-card__link")
    ).toHaveAttribute("href", "#/fund/000300");
    expect(stub.diagnosisCalls).toBe(1);
    expect(stub.strategyParams[0], "默认全选不得传 strategy").toEqual([]);
  });

  test("勾选 2 个策略：URL 出现 2 个 strategy= 参数（验收 9）", async ({
    page
  }) => {
    test.setTimeout(240_000);
    const stub = await stubApi(page);
    await openPage(page);

    // 先取消一个，再勾回来 ⇒ 触发一次「2 个 code」的请求
    await toggleStrategy(page, "趋势跟踪");
    await toggleStrategy(page, "趋势跟踪");

    await expect
      .poll(
        () => stub.strategyParams.filter(codes => codes.length === 2).length,
        {
          timeout: 60_000
        }
      )
      .toBeGreaterThan(0);

    const last = stub.strategyParams.at(-1) ?? [];
    expect(last, "后端 getlist 必须能收到 2 个 strategy 参数").toHaveLength(2);
    expect(last).toContain("trend_following");
    expect(
      new Set(last).size,
      "不得出现 strategy[0]/strategy[1] 这类索引形态"
    ).toBe(2);
  });

  test("状态切「只看需关注」：仅剩 reduce/sell 行，横条数值逐字不变（验收 10）", async ({
    page
  }) => {
    test.setTimeout(240_000);
    const stub = await stubApi(page);
    await openPage(page);

    const before = await overview(page).innerText();
    const callsBefore = stub.diagnosisCalls;

    await page.getByRole("tab", { name: "只看需关注" }).click();

    // 000300 只剩 reduce 信号；110020 只有 hold ⇒ 整行消失
    await expect(rows(page)).toHaveCount(1);
    await expect(card(page)).toContainText("跌破短期线、长期线上方");
    // 同一标的的 hold 信号（站上快线）必须一起被筛掉——保留它就不是「只看需关注」了
    await expect(card(page)).not.toContainText("站上快线");

    expect(await overview(page).innerText(), "总览横条恒为全量口径").toBe(
      before
    );
    expect(stub.diagnosisCalls, "状态筛选不得发请求").toBe(callsBefore);
  });

  test("筛选到无匹配：出现专属文案，且不出现「还没有持仓」（验收 11）", async ({
    page
  }) => {
    test.setTimeout(240_000);
    await stubApi(page);
    await openPage(page);

    // 只留「波段交易」：000300 只剩 hold，110020 没有该策略的信号 ⇒ 整表为空
    await toggleStrategy(page, "趋势跟踪");
    await page.getByRole("tab", { name: "只看需关注" }).click();

    await expect(card(page)).toContainText("当前筛选下没有匹配的信号");
    await expect(card(page)).toContainText("重置筛选");
    await expect(card(page)).not.toContainText("还没有持仓");
  });

  test("重置筛选：回到全策略 + 全部状态（P1-3）", async ({ page }) => {
    test.setTimeout(240_000);
    await stubApi(page);
    await openPage(page);

    await toggleStrategy(page, "趋势跟踪");
    await page.getByRole("tab", { name: "只看需关注" }).click();
    await expect(card(page)).toContainText("当前筛选下没有匹配的信号");

    await card(page).getByRole("button", { name: "重置筛选" }).click();

    await expect(rows(page)).toHaveCount(2);
    await expect(page.getByRole("tab", { name: "全部" })).toHaveAttribute(
      "aria-selected",
      "true"
    );
  });

  test("连点策略筛选：列表与最后一次勾选一致（验收 12）", async ({ page }) => {
    test.setTimeout(240_000);
    const stub = await stubApi(page);
    await openPage(page);

    // 连点三下，且中间**故意经过一次「全不选」**（空选不发请求，见 useStrategyConfig 单测）：
    // 取消波段 ⇒ [trend]；取消趋势 ⇒ 空（此步不该出网）；再勾回趋势 ⇒ [trend]
    await toggleStrategy(page, "波段交易");
    await toggleStrategy(page, "趋势跟踪");
    await toggleStrategy(page, "趋势跟踪");

    await expect
      .poll(() => stub.strategyParams.at(-1) ?? [], { timeout: 60_000 })
      .toEqual(["trend_following"]);

    // 只勾「趋势跟踪」⇒ 两只标的都还有信号（000300 reduce、110020 hold）
    await expect(rows(page)).toHaveCount(2);
    await expect(card(page)).toContainText("趋势跟踪");
    await expect(card(page)).not.toContainText("波段交易");
  });

  test("行为画像失败只降级自身卡：诊断信号仍渲染（2026-12-10）", async ({
    page
  }) => {
    test.setTimeout(240_000);
    await stubApi(page);
    // 更具体的路由后注册 ⇒ 优先命中：模拟 behavior 端 500 / 超时后的失败态
    await page.route(/\/api\/strategy\/engine\/behavior\//, route =>
      route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ message: "boom" })
      })
    );
    await openPage(page);

    await expect(rows(page)).toHaveCount(2);
    await expect(card(page)).not.toContainText("诊断信号加载失败");
    // 2026-12-21 行为画像从诊断卡拆成独立看板卡：失败提示落在自己的卡里，
    // 不得再跑到诊断卡的文案中，也不阻断逐标的信号。
    await expect(page.locator(".behavior-profile-card")).toContainText(
      "行为画像暂不可用"
    );
    await expect(card(page)).not.toContainText("行为画像暂不可用");
    await expect(overview(page)).toHaveCount(0);
  });

  test("「立即检查提醒」提示含「新增」与两个分项", async ({ page }) => {
    test.setTimeout(240_000);
    await stubApi(page);
    await openPage(page);

    await page.getByRole("button", { name: /立即检查提醒/ }).click();
    await expect(page.locator(".el-message")).toContainText("新增 2 条提醒");
    await expect(page.locator(".el-message")).toContainText("配比 1");
    await expect(page.locator(".el-message")).toContainText("状态变化 1");
  });
});
