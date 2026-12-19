import { API_ROUTE } from "./support/api-route";
import { expect, test, type Page } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 首页「策略信号」卡（原「近期动态」，`docs/design/strategy-diagnosis-in-notifications.md` §4.2）。
 *
 * 换了数据源就换来三件事必须钉住：
 * 1. **名字要真**：标题是「策略信号」，页面上不再有「近期动态」；
 * 2. **失败不得冒充空**：旧实现用 `v-else` 恒写「数据加载中…」，失败和空态读者分不清；
 *    新实现失败态是显式报错 + 重试，且不能同时出现任何空态文案；
 * 3. **点行能走**：落到产品详情并带 `?section=signal&strategy=`。
 *
 * 首页取 3 条：桩给 4 条，多出来的一条须显示「另有 1 条」。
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

interface StubSignal {
  strategy_code: string;
  action: string;
  reason: string;
  metrics: Record<string, unknown>;
  as_of: string;
  state_since?: string | null;
}

interface StubDiagnosisItem {
  symbol: string;
  name: string;
  asset_type: string;
  sample_size: number;
  as_of: string;
  data_sufficient: boolean;
  signals: StubSignal[];
}

const signal = (code: string, action: string, asOf: string): StubSignal => ({
  strategy_code: code,
  action,
  reason: "规则按阈值算出的状态",
  metrics: {},
  as_of: asOf
});

/** 4 条信号（sell / reduce / hold / buy 各一条）⇒ 首页取 3 条 + 「另有 1 条」 */
const SIGNAL_ITEMS: StubDiagnosisItem[] = [
  {
    symbol: "000300",
    name: "沪深300",
    asset_type: "fund",
    sample_size: 260,
    as_of: "2026-12-09",
    data_sufficient: true,
    signals: [signal("trend_following", "sell", "2026-12-09")]
  },
  {
    symbol: "110020",
    name: "易方达中小盘",
    asset_type: "fund",
    sample_size: 260,
    as_of: "2026-12-08",
    data_sufficient: true,
    signals: [signal("swing", "reduce", "2026-12-08")]
  },
  {
    symbol: "161725",
    name: "招商中证白酒",
    asset_type: "fund",
    sample_size: 260,
    as_of: "2026-12-07",
    data_sufficient: true,
    signals: [signal("swing", "hold", "2026-12-07")]
  },
  {
    symbol: "512880",
    name: "证券ETF",
    asset_type: "etf",
    sample_size: 260,
    as_of: "2026-12-06",
    data_sufficient: true,
    signals: [signal("trend_following", "buy", "2026-12-06")]
  }
];

type DiagnosisMode = "ok" | "fail" | "empty" | "nosignal";

interface StubHandle {
  state: { diagnosis: DiagnosisMode };
}

async function stubApi(
  page: Page,
  opts: { diagnosis?: DiagnosisMode } = {}
): Promise<StubHandle> {
  const handle: StubHandle = { state: { diagnosis: opts.diagnosis ?? "ok" } };

  await page.route(API_ROUTE, route => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    const json = (data: unknown) =>
      route.fulfill({ json: { data, message: "ok", error_code: 0 } });

    if (path === "/api/notifications/") {
      return json({
        items: [],
        total: 0,
        unread_count: 0,
        counts: { todo: 0, fyi: 0, archive: 0 },
        banner: null
      });
    }
    if (path === "/api/strategy/engine/strategies/") {
      return json(STRATEGIES);
    }
    if (path === "/api/strategy/engine/diagnosis/") {
      if (handle.state.diagnosis === "fail") {
        return route.fulfill({
          status: 500,
          json: { data: null, message: "诊断服务不可用", error_code: 50000 }
        });
      }
      if (handle.state.diagnosis === "empty") {
        return json({ family_id: 1, holding_count: 0, items: [] });
      }
      if (handle.state.diagnosis === "nosignal") {
        return json({
          family_id: 1,
          holding_count: 1,
          items: [
            {
              ...SIGNAL_ITEMS[0],
              signals: [signal("trend_following", "watch", "2026-12-09")]
            }
          ]
        });
      }
      return json({
        family_id: 1,
        holding_count: SIGNAL_ITEMS.length,
        items: SIGNAL_ITEMS
      });
    }
    // 兜底 404：首页其它接口（summary / xirr / 温度 / 日历）失败由各自卡片降级，不影响本卡
    return route.fulfill({
      status: 404,
      json: { data: null, message: "e2e 未打桩", error_code: 40400 }
    });
  });

  return handle;
}

const feed = (page: Page) => page.locator(".welcome-signal");

test.describe.configure({ mode: "serial" });

test.describe("首页 · 策略信号卡", () => {
  test.setTimeout(240_000);

  test.beforeEach(async ({ context, baseURL }) => {
    await injectSupabaseSession(context, baseURL!);
  });

  test("标题是「策略信号」、取 3 条并提示另有 1 条、点行落到详情", async ({
    page
  }) => {
    await stubApi(page);
    await page.goto("/#/welcome", { waitUntil: "commit" });

    const card = feed(page);
    await expect(card).toBeVisible({ timeout: 150_000 });
    await expect(card).toContainText("策略信号");
    await expect(card.locator(".welcome-signal__row")).toHaveCount(3);
    await expect(card).toContainText("另有 1 条");

    // 旧名字不再出现在首页（同名文案由新卡接管）
    await expect(page.getByText("近期动态")).toHaveCount(0);

    // 第一条 = 关注度最高（sell）
    const first = card.locator(".welcome-signal__row").first();
    await expect(first).toContainText("沪深300");
    await expect(first).toContainText("跌破长期线");

    await first.click();
    await expect(page).toHaveURL(
      /#\/fund\/000300\?section=signal&strategy=trend_following/
    );
  });

  test("失败态：显式报错 + 重试，不伪装成空态", async ({ page }) => {
    const stub = await stubApi(page, { diagnosis: "fail" });
    await page.goto("/#/welcome", { waitUntil: "commit" });

    const card = feed(page);
    await expect(card.getByRole("alert")).toContainText("信号暂时取不到", {
      timeout: 150_000
    });
    // 失败不能同时说「暂无触发中的信号」或「还没有可诊断的持仓」
    await expect(card).not.toContainText("暂无触发中的信号");
    await expect(card).not.toContainText("还没有可诊断的持仓");
    // 也不该退回旧实现那句「数据加载中…」
    await expect(card).not.toContainText("数据加载中");

    stub.state.diagnosis = "ok";
    await card.getByRole("button", { name: "重试" }).click();
    await expect(card.locator(".welcome-signal__row")).toHaveCount(3);
    await expect(card.getByRole("alert")).toHaveCount(0);
  });

  test("空态：无持仓说「还没有可诊断的持仓」", async ({ page }) => {
    await stubApi(page, { diagnosis: "empty" });
    await page.goto("/#/welcome", { waitUntil: "commit" });

    await expect(feed(page)).toContainText("还没有可诊断的持仓", {
      timeout: 150_000
    });
  });

  test("空态：有持仓但全部 watch ⇒ 只说「暂无触发中的信号」", async ({
    page
  }) => {
    await stubApi(page, { diagnosis: "nosignal" });
    await page.goto("/#/welcome", { waitUntil: "commit" });

    const card = feed(page);
    await expect(card).toContainText("暂无触发中的信号", {
      timeout: 150_000
    });
    await expect(card).not.toContainText("还没有可诊断的持仓");
  });
});
