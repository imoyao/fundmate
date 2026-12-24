import { API_ROUTE } from "./support/api-route";
import { expect, test, type Page } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";
import { fundProfileFixture } from "./fixtures/productDetail";

/**
 * 产品详情 · 策略信号区块（`docs/design/strategy-diagnosis-in-notifications.md` §4.3 / §4.4）。
 *
 * 五条判据：
 * 1. **锚点与位置**：`#nav-signal` 紧跟 `#nav-pro`（设计钉死的位置），且直接挂区块根
 *    （`ProductDetailSections` 是多根组件，包一层壳会被 `[id^="nav-"]` 扫描漏掉）；
 * 2. **取数口径**：单标的一定走 `symbol=`，**不是** `strategy=[symbol]`——后者是策略 code，
 *    串了会被后端当未知策略忽略，变成「跑全量持仓」，既贵又答错问题；
 * 3. **`?section=signal&strategy=` 深链**：滚到该区块 + 命中策略那行高亮；
 * 4. **失败不冒充空**：显式报错 + 重试，不出现空态文案；
 * 5. **空态**：样本不足 / 只有 watch 都不渲染行，走空态文案；非 fund/stock/etf 整块不渲染。
 */

const NAME = "永赢北证50成份指数发起C";
const SYMBOL = "023887";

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

interface StubSignal {
  strategy_code: string;
  action: string;
  reason: string;
  metrics: Record<string, unknown>;
  as_of: string;
}

function signal(code: string, action: string): StubSignal {
  return {
    strategy_code: code,
    action,
    reason: "规则按阈值算出的状态",
    metrics: {},
    as_of: "2026-12-09"
  };
}

/**
 * 单标的诊断响应（后端 `diagnose_symbol` 的**原样形状**）：
 * - `data` 是单个 `DiagnosisItem`，不是 `{items}`；
 * - `name` / `asset_type` 为空串（视图只传 symbol）⇒ 前端必须用 resolve 结果覆盖；
 * - 不经 `attach_state_since` ⇒ 没有 `state_since`，页面不得渲染「该状态自 X 日起」。
 */
function symbolDiagnosis(signals: StubSignal[], dataSufficient = true) {
  return {
    symbol: SYMBOL,
    name: "",
    asset_type: "",
    sample_size: dataSufficient ? 260 : 0,
    as_of: "2026-12-09",
    data_sufficient: dataSufficient,
    signals
  };
}

type DiagnosisMode = "ok" | "fail" | "empty" | "insufficient";

interface StubHandle {
  state: { diagnosis: DiagnosisMode };
  /** 每次诊断请求的查询参数（repeat 参数下 getAll 才是真实视角） */
  queries: Array<{ symbol: string | null; strategy: string[] }>;
}

async function stubApi(
  page: Page,
  opts: { diagnosis?: DiagnosisMode } = {}
): Promise<StubHandle> {
  const handle: StubHandle = {
    state: { diagnosis: opts.diagnosis ?? "ok" },
    queries: []
  };

  // 兜底 404 先注册（Playwright 后注册者优先）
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
          asset_type: { fund: "基金" },
          market: { CN_A: "A股" },
          venue: { OTC: "场外" }
        },
        message: "ok"
      }
    })
  );
  await page.route("**/api/products/resolve/**", route =>
    route.fulfill({
      status: 200,
      json: {
        data: {
          symbol: SYMBOL,
          asset_type: "fund",
          market: "CN_A",
          venue: "OTC",
          display_name: NAME,
          in_watchlist: true,
          has_position: true,
          has_history: true,
          source: "position"
        },
        message: "ok"
      }
    })
  );
  await page.route("**/api/products/fund-profile/**", route =>
    route.fulfill({
      status: 200,
      json: { data: fundProfileFixture(), message: "ok" }
    })
  );
  await page.route("**/api/products/fund-holdings-detail/**", route =>
    route.fulfill({
      status: 200,
      json: {
        data: {
          applicable: true,
          has_industry: true,
          has_holding: true,
          industries: [
            {
              scheme: "csrc",
              scheme_label: "证监会门类",
              is_primary: true,
              report_period: "2026Q2",
              report_date: "2026-06-30",
              total_ratio: 89.0,
              items: [
                { industry_code: "C", industry_name: "制造业", ratio: 30.5 }
              ]
            }
          ],
          holdings: {
            rows: [
              {
                rank: 1,
                stock_code: "600519",
                stock_name: "贵州茅台",
                ratio: 9.87
              }
            ],
            basis: "top10",
            basis_label: "前十大（季报）",
            report_period: "2026Q2",
            report_date: "2026-06-30",
            shown_total_ratio: 9.87
          },
          as_of: "2026-06-30",
          source: "东方财富"
        },
        message: "ok"
      }
    })
  );
  await page.route("**/api/positions/**", route =>
    route.fulfill({
      status: 200,
      json: { data: [], total: 0, page: 1, per_page: 100, message: "ok" }
    })
  );
  await page.route("**/api/strategy/engine/strategies/**", route =>
    route.fulfill({
      status: 200,
      json: { data: STRATEGIES, message: "ok" }
    })
  );
  await page.route("**/api/strategy/engine/diagnosis/**", route => {
    const url = new URL(route.request().url());
    handle.queries.push({
      symbol: url.searchParams.get("symbol"),
      strategy: url.searchParams.getAll("strategy")
    });
    const mode = handle.state.diagnosis;
    if (mode === "fail") {
      return route.fulfill({
        status: 500,
        json: { data: null, message: "诊断服务不可用", error_code: 50000 }
      });
    }
    if (mode === "empty") {
      return route.fulfill({
        status: 200,
        json: {
          data: symbolDiagnosis([signal("trend_following", "watch")]),
          message: "ok"
        }
      });
    }
    if (mode === "insufficient") {
      return route.fulfill({
        status: 200,
        json: {
          data: symbolDiagnosis([signal("trend_following", "sell")], false),
          message: "ok"
        }
      });
    }
    return route.fulfill({
      status: 200,
      json: {
        data: symbolDiagnosis([
          signal("trend_following", "sell"),
          signal("swing", "hold")
        ]),
        message: "ok"
      }
    });
  });

  return handle;
}

const section = (page: Page) => page.locator("#nav-signal");
const rows = (page: Page) => section(page).locator(".product-signal__row");

test.describe.configure({ mode: "serial" });

test.describe("产品详情 · 策略信号区块", () => {
  test.setTimeout(240_000);

  test.beforeEach(async ({ context, baseURL }) => {
    await injectSupabaseSession(context, baseURL!);
  });

  test("紧跟 #nav-pro 渲染，且只按 symbol 取数（不是 strategy）", async ({
    page
  }) => {
    const stub = await stubApi(page);
    await page.goto(`/#/fund/${SYMBOL}`, { waitUntil: "commit" });

    await expect(section(page)).toBeVisible({ timeout: 120_000 });
    await expect(rows(page)).toHaveCount(2);
    await expect(section(page)).toContainText("趋势跟踪");
    await expect(section(page)).toContainText("跌破长期线");
    // symbol= 分支没有快照 ⇒ 不得凭空渲染「该状态自 X 日起」
    await expect(section(page)).not.toContainText("该状态自");

    // 位置：紧跟 #nav-pro（设计 §4.3 钉死；e2e 比 DOM 顺序，不看像素）
    const order = await page.evaluate(() => {
      const ids = Array.from(
        document.querySelectorAll('.product-detail__main [id^="nav-"]')
      ).map(el => el.id);
      const proIndex = ids.indexOf("nav-pro");
      const signalIndex = ids.indexOf("nav-signal");
      return { ids, proIndex, signalIndex };
    });
    expect(order.proIndex).toBeGreaterThanOrEqual(0);
    expect(order.signalIndex).toBe(order.proIndex + 1);
    // 锚点直接挂区块根：不能是空壳容器（里面必须有真实内容）
    await expect(section(page).locator(".card-block").first()).toBeVisible();

    // 取数口径（#3748 级回归）：symbol= 而不是 strategy=
    expect(stub.queries.length).toBeGreaterThan(0);
    const query = stub.queries[stub.queries.length - 1];
    expect(query.symbol).toBe(SYMBOL);
    expect(query.strategy).toEqual([]);
  });

  test("?section=signal&strategy= 深链：滚动到区块并高亮命中的策略行", async ({
    page
  }) => {
    await stubApi(page);
    await page.goto(
      `/#/fund/${SYMBOL}?section=signal&strategy=trend_following`,
      { waitUntil: "commit" }
    );

    // 高亮只持续 1.2s ⇒ 先抓它，再做别的断言
    const hit = section(page).locator(".product-signal__row.is-highlight");
    await expect(hit).toHaveCount(1, { timeout: 120_000 });
    await expect(hit).toContainText("趋势跟踪");

    await expect(section(page)).toBeInViewport();
  });

  test("诊断失败：显式报错 + 重试恢复，不伪装成空态", async ({ page }) => {
    const stub = await stubApi(page, { diagnosis: "fail" });
    await page.goto(`/#/fund/${SYMBOL}`, { waitUntil: "commit" });

    await expect(section(page).getByRole("alert")).toContainText(
      "策略信号暂时取不到",
      { timeout: 120_000 }
    );
    await expect(section(page)).not.toContainText(
      "这只标的当前没有触发中的信号"
    );
    await expect(rows(page)).toHaveCount(0);

    stub.state.diagnosis = "ok";
    await section(page).getByRole("button", { name: "重试" }).click();
    await expect(rows(page)).toHaveCount(2);
    await expect(section(page).getByRole("alert")).toHaveCount(0);
  });

  test("只有 watch：空态「这只标的当前没有触发中的信号」", async ({ page }) => {
    await stubApi(page, { diagnosis: "empty" });
    await page.goto(`/#/fund/${SYMBOL}`, { waitUntil: "commit" });

    await expect(section(page)).toContainText("这只标的当前没有触发中的信号", {
      timeout: 120_000
    });
    await expect(rows(page)).toHaveCount(0);
  });

  test("样本不足（data_sufficient=false）：不展示不可信结论，走空态", async ({
    page
  }) => {
    await stubApi(page, { diagnosis: "insufficient" });
    await page.goto(`/#/fund/${SYMBOL}`, { waitUntil: "commit" });

    await expect(section(page)).toContainText("这只标的当前没有触发中的信号", {
      timeout: 120_000
    });
    await expect(rows(page)).toHaveCount(0);
  });

  test("经理页：整块不渲染（无死链、无空壳）", async ({ page }) => {
    await stubApi(page);
    // 后注册覆盖：resolve 改判经理品类；走势无序列源
    await page.route("**/api/products/resolve/**", route =>
      route.fulfill({
        status: 200,
        json: {
          data: {
            symbol: "MGR0001",
            asset_type: "manager",
            market: null,
            venue: null,
            display_name: "测试经理",
            in_watchlist: false,
            has_position: false,
            has_history: false,
            source: "search"
          },
          message: "ok"
        }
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

    await page.goto("/#/manager/MGR0001", { waitUntil: "commit" });
    await expect(page.locator(".mgr-section")).toBeVisible({
      timeout: 120_000
    });
    await expect(section(page)).toHaveCount(0);
  });
});
