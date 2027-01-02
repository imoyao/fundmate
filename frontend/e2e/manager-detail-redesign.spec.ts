import { expect, test } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";
import { createAgentChatStub } from "./support/agent-chat";

/**
 * 基金经理详情页重设计（2026-12-17，方案 v5 路径 A）回归网。
 *
 * 钉住四件「看代码像改好了、真跑可能没改」的事：
 * 1. **去重**：姓名只由 PageHeaderBar 页头给出，经理卡内零次（#2107）；
 *    「最佳回报」数值只出现一次；基金名只在任职基金列表出现，重仓区标题不再重复它。
 * 2. **风格标签上移**：风格胶囊渲染在指标条之前（头部），且重仓区不再有第二份。
 * 3. **问这个**：页头右上角按钮点击后落到 `/agent/chat`，query 带 from=detail /
 *    asset_type=manager / auto=1；接收端直接作答（自动发送，thinking=fast），
 *    首轮问题是经理语义（任职回报/回撤），不带 MGR_ 哈希。
 * 4. **双向联动**：经理页基金名 → 基金详情路由；基金详情经理名 → 经理页路由；
 *    且两处都不再渲染「代表作」徽标（is_classic 真实数据零标记，假绿）。
 *
 * 接口全部 page.route 打桩（docs/dev/frontend-e2e.md §7），不依赖后端。
 * 反向验证：
 * - 在 Identity 卡内恢复姓名 span / 恢复「{{name}} 的现任基金最佳回报」文案 → 去重用例红；
 * - 去掉标签区浅底或把 identity 间距改回 28px → 标签区用例红；
 * - 把风格胶囊移回 ManagerHoldings → 上移用例红；
 * - 把 from 改回 watchlist 或去掉 auto=1 / fast → 问这个用例红；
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
  // B 阶段：见基行事 FOF 画像（董辰真实数据）
  fof_experience_years: 5.99,
  fof_scale_yi: 258.64,
  fof_fund_count: 10,
  fof_bio: "上海理工大学金融学硕士，曾任长江证券首席分析师。",
  fof_annual: [
    {
      year: 2020,
      annual_yield: 0.0198,
      max_drawdown: -0.0628,
      return_rate: 0.0476
    },
    {
      year: 2021,
      annual_yield: 0.2016,
      max_drawdown: -0.0601,
      return_rate: 0.2097
    },
    {
      year: 2022,
      annual_yield: 0.0097,
      max_drawdown: -0.1021,
      return_rate: 0.0101
    },
    {
      year: 2023,
      annual_yield: 0.0406,
      max_drawdown: -0.0633,
      return_rate: 0.0432
    },
    {
      year: 2024,
      annual_yield: 0.1287,
      max_drawdown: -0.0929,
      return_rate: 0.1425
    },
    {
      year: 2025,
      annual_yield: 0.0911,
      max_drawdown: -0.0255,
      return_rate: 0.0958
    },
    {
      year: 2026,
      annual_yield: -0.009,
      max_drawdown: -0.0734,
      return_rate: -0.013
    }
  ],
  fof_tenure_annualized: 0.0742,
  fof_source: "见基行事MCP（fundfof.com）",
  fof_updated_at: "2026-07-23T08:00:34",
  fof_as_of: {
    profile: "2026-12-17",
    annual: "2026-12-31",
    turnover: "2026-06-30"
  },
  fund_count: 1,
  active_fund_count: 1,
  // 代表作（#1864）：后端口径「在任满 1 年 · 权益类优先 · 任期年化」；
  // basis 只喂给问号悬停，页面正文不该出现那套解释文字。
  representative: {
    fund_code: FUND_CODE,
    fund_name: FUND_NAME,
    fund_type: "混合型",
    start_date: "2020-07-29",
    tenure_days: 2264,
    annualized_return: 0.0742,
    is_co_managed: false,
    is_classic: false,
    basis:
      "在任满 1 年 · 权益类优先 · 按任期年化挑选；年化差 ≤3 个百分点时独立管理优先"
  },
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
          has_history: false,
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

  test("去重：姓名只在页头，卡内不重复；最佳回报/基金名各一次", async ({
    page
  }) => {
    await page.goto(`/#/manager/${MGR_SYMBOL}`);
    const card = page.locator(".mgr-section");
    await expect(card).toBeVisible({ timeout: 60_000 });

    // #2107：页头给名称+品类，卡内再排一次即纯重复。姓名只在页头出现
    await expect(page.locator(".page-header__title")).toContainText(MGR_NAME);
    await expect(page.locator(".mgr-section__name")).toHaveCount(0);
    expect(await card.getByText(MGR_NAME, { exact: true }).count()).toBe(0);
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
    // 视觉对齐 HTML 原型：标题 + 来源副标，主档标签走品牌色（is-key）
    await expect(page.locator(".mgr-section__styles-title")).toContainText(
      "风格标签"
    );
    await expect(page.locator(".mgr-section__styles-src")).toContainText(
      "本地持仓归纳"
    );
    await expect(page.locator(".mgr-section__style-badge.is-key")).toHaveCount(
      1
    );

    // UI 精修：标签区是独立浅底块；身份行与标签属同组（8px），
    // 标签到指标才拉开（20px）——防「组内 28px / 组间 12px」节奏倒挂回潮
    const stylesBg = await page
      .locator(".mgr-section__styles")
      .evaluate(e => getComputedStyle(e).backgroundColor);
    expect(stylesBg).not.toBe("rgba(0, 0, 0, 0)");
    const identityGap = await page
      .locator(".mgr-section__identity")
      .evaluate(e => parseFloat(getComputedStyle(e).marginBottom));
    const metricsGap = await page
      .locator(".mgr-section__metrics")
      .evaluate(e => parseFloat(getComputedStyle(e).marginTop));
    expect(identityGap).toBeLessThan(metricsGap);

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

  test("代表作一格：基金名 + 任期年化；口径只在问号悬停，不铺在页面上", async ({
    page
  }) => {
    await page.goto(`/#/manager/${MGR_SYMBOL}`);
    const rep = page.locator(".mgr-section__representative");
    await expect(rep).toBeVisible({ timeout: 60_000 });
    await expect(rep).toContainText(FUND_NAME);
    await expect(rep).toContainText("任期年化");
    // 口径原文绝不进页面正文（owner：不要解释性文字，用问号悬停给一句）
    await expect(rep).not.toContainText("权益类优先");
    await expect(page.locator(".mgr-section__rep-tip")).toHaveCount(1);
  });

  test("问这个：页头右上角入口 → AgentChat，直接作答且 thinking=fast", async ({
    page
  }) => {
    // 入口带 auto=1 会自动发送，故对话桩必须在点击前装好（否则抢跑）
    const chat = createAgentChatStub({
      turns: [
        {
          type: "result",
          content: "已根据经理任职回报整理完毕（E2E 桩响应）。",
          data: {},
          session_id: "sess-e2e-manager-ask"
        }
      ],
      fallback: true
    });
    await chat.install(page);

    await page.goto(`/#/manager/${MGR_SYMBOL}`);
    // 2026-12-25：入口从经理卡「基金公司」旁移入页头右上角，避免误读成问公司
    const ask = page.getByLabel(`问这个：${MGR_NAME}`);
    await expect(ask).toBeVisible();
    await expect(page.locator(".mgr-section__ask")).toHaveCount(0);
    await ask.click();
    await expect(page).toHaveURL(/#\/agent\/chat\?/);

    const url = page.url();
    expect(url).toContain("from=detail");
    expect(url).toContain("asset_type=manager");
    expect(url).toContain("auto=1"); // 直接作答标记
    expect(decodeURIComponent(url)).toContain(MGR_NAME);

    // 接收端自动发出首轮：经理语义问题、不含 MGR_ 哈希、强制 fast 不深度思考
    await expect(page.getByText("E2E 桩响应")).toBeVisible({ timeout: 60_000 });
    expect(chat.payloads).toHaveLength(1);
    const payload = JSON.parse(chat.payloads[0]);
    expect(payload.thinking).toBe("fast");
    expect(payload.message).toContain(MGR_NAME);
    expect(payload.message).toContain("任职回报");
    expect(payload.message).not.toContain("MGR_");
  });

  test("双向跳转：经理页基金名→基金详情，基金页经理名→经理页", async ({
    page
  }) => {
    // 正向：经理页基金名 → 基金详情
    await page.goto(`/#/manager/${MGR_SYMBOL}`);
    await page.locator(".mgr-section__fund-link").first().click();
    await expect(page).toHaveURL(new RegExp(`/#/fund/${FUND_CODE}`));

    // 反向：基金详情页经理名 → 经理页
    // 2027-01 首屏重构：经理链接从「基金资料」事实格移入概览卡事实网格（.ov-fact__link）
    await page.goto(`/#/fund/${FUND_CODE}`);
    await page
      .locator(".product-detail__overview .ov-fact__link")
      .first()
      .click();
    // mgr_code 是库内裸码（小写），经理页 URL 用 MGR_ 前缀；路由大小写不敏感，
    // 断言按大小写归一，避免把「非功能性大小写差异」写成假红。
    await expect(page).toHaveURL(new RegExp(`/#/manager/${MGR_SYMBOL}`, "i"));

    // 两处都不渲染「代表作」徽标（假绿）
    await expect(
      page.locator(".mgr-section__badge", { hasText: "代表作" })
    ).toHaveCount(0);
  });
});

test.describe("基金经理详情页 B 阶段（FOF 真实画像）", () => {
  test.setTimeout(180_000);

  test.beforeEach(async ({ context, baseURL, page }) => {
    await injectSupabaseSession(context, baseURL!);
    await stubApi(page);
  });

  test("FOF 画像：从业年限/规模/在管数用真实值，任职年化与最佳回报分开", async ({
    page
  }) => {
    await page.goto(`/#/manager/${MGR_SYMBOL}`);
    const card = page.locator(".mgr-section");
    await expect(card).toBeVisible({ timeout: 60_000 });

    const metrics = card.locator(".mgr-section__metrics");
    // 从业年限用 FOF experience_time（5.99），不是本地 tenure_display 的「9 年又 292 天」
    await expect(metrics.getByText("5.99 年")).toBeVisible();
    expect(await metrics.innerText()).not.toContain("9 年又 292 天");
    // 管理规模用 FOF net_value 换算值
    await expect(metrics.getByText("258.64")).toBeVisible();
    // 任职以来年化（+7.42%）与最佳回报（+297.54%）是两个不同的数，各自成格
    await expect(metrics.getByText("+7.42%")).toBeVisible();
    await expect(metrics.getByText("+297.54%")).toBeVisible();
    await expect(metrics.getByText("任职以来年化")).toBeVisible();
  });

  test("分年度年化柱图：红涨绿跌、7 年数据、来源行原样保留", async ({
    page
  }) => {
    await page.goto(`/#/manager/${MGR_SYMBOL}`);
    await expect(page.locator(".mgr-section")).toBeVisible({ timeout: 60_000 });

    const chart = page.locator(".annual-chart");
    await expect(chart).toBeVisible();
    await expect(chart.getByText("分年度年化")).toBeVisible();
    // 7 根柱（2020-2026），正柱用涨色、负柱（2026）用跌色
    await expect(chart.locator(".annual-chart__bar")).toHaveCount(7);
    const riseBars = chart.locator(
      ".annual-chart__bar:not(.annual-chart__bar--down)"
    );
    const fallBars = chart.locator(".annual-chart__bar--down");
    expect(await riseBars.count()).toBe(6);
    expect(await fallBars.count()).toBe(1);
    const riseBg = await riseBars
      .first()
      .evaluate(e => getComputedStyle(e).backgroundColor);
    const fallBg = await fallBars
      .first()
      .evaluate(e => getComputedStyle(e).backgroundColor);
    expect(riseBg).not.toBe(fallBg);

    // 履历原文（FOF back_ground）展示，非设计稿自拟定性判断
    await expect(page.locator(".mgr-section__bio")).toContainText("金融学硕士");
    // FOF 出处行原样保留品牌名（工具契约 display_required）
    await expect(page.locator(".mgr-section__source")).toContainText(
      "数据来源：见基行事MCP（fundfof.com）"
    );
  });

  test("无 FOF 数据时诚实降级：柱图/来源行不渲染，本地指标仍在", async ({
    page
  }) => {
    // 覆盖 manager-profile 桩为无 FOF 字段（模拟首次访问拉取失败）
    await page.route("**/api/products/manager-profile/**", route => {
      const rest = Object.fromEntries(
        Object.entries(profileData).filter(([key]) => !key.startsWith("fof_"))
      );
      return route.fulfill({
        status: 200,
        json: { data: rest, message: "ok" }
      });
    });
    await page.goto(`/#/manager/${MGR_SYMBOL}`);
    await expect(page.locator(".mgr-section")).toBeVisible({ timeout: 60_000 });

    await expect(page.locator(".annual-chart")).toHaveCount(0);
    await expect(page.locator(".mgr-section__source")).toHaveCount(0);
    await expect(page.locator(".mgr-section__bio")).toHaveCount(0);
    // 本地指标仍展示（回落 tenure_display / scale_display）
    const metrics = page.locator(".mgr-section__metrics");
    await expect(metrics.getByText("9 年又 292 天")).toBeVisible();
    await expect(metrics.getByText("+297.54%")).toBeVisible();
  });
});
