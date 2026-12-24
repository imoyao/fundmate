import { API_ROUTE } from "./support/api-route";
import { expect, test, type Page } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 消息中心：顶部「当前策略信号」区块 + 列表 UI 对齐 `notifications-ia.md` §7.3 / §8。
 *
 * 判据都在「用户能看到的事实」上：
 * 1. 区块在分段控制器**之前**，且不参与三段计数（计数只来自消息接口的 `counts`）；
 * 2. 只取前 5 条，多出来的显式提示「另有 n 条」；点行落到产品详情并带 `?section=signal`；
 * 3. **失败不得伪装成空**——报错 + 重试，且不出现任何空态文案（AGENTS.md 同族）；
 * 4. 空态区分「没有可诊断的持仓」与「有持仓但没触发」；
 * 5. 列表 UI：焦点行左侧 2px 竖条、折叠后缀写「已折叠 n 次」、行内只留「标为已读」；
 * 6. 批量已读：按钮 `全部已读 {n}`、确认分层 + 成功后显式回执。
 *
 * 文案是 `diagnosisModel.ts` 的 `SIGNAL_FEED_TEXTS`（唯一出口），这里直接断言字面量——
 * 文案被改动时这条用例应当转红，让人确认是不是有意改的。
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

/**
 * 4 个标的 / 7 条信号（sell×2、reduce×2、hold×2、buy×1）。
 * 截断拿 5 条后应显示「另有 2 条」——数量对不上就说明截断 / total 口径错了。
 */
const SIGNAL_ITEMS: StubDiagnosisItem[] = [
  {
    symbol: "000300",
    name: "沪深300",
    asset_type: "fund",
    sample_size: 260,
    as_of: "2026-12-09",
    data_sufficient: true,
    signals: [
      signal("trend_following", "sell", "2026-12-09"),
      signal("swing", "reduce", "2026-12-09")
    ]
  },
  {
    symbol: "110020",
    name: "易方达中小盘",
    asset_type: "fund",
    sample_size: 260,
    as_of: "2026-12-08",
    data_sufficient: true,
    signals: [
      signal("trend_following", "sell", "2026-12-08"),
      signal("swing", "hold", "2026-12-08")
    ]
  },
  {
    symbol: "161725",
    name: "招商中证白酒",
    asset_type: "fund",
    sample_size: 260,
    as_of: "2026-12-07",
    data_sufficient: true,
    signals: [
      signal("trend_following", "hold", "2026-12-07"),
      signal("swing", "buy", "2026-12-07")
    ]
  },
  {
    symbol: "512880",
    name: "证券ETF",
    asset_type: "etf",
    sample_size: 260,
    as_of: "2026-12-07",
    data_sufficient: true,
    signals: [signal("trend_following", "reduce", "2026-12-07")]
  }
];

const NOTICE_ITEMS = [
  {
    id: 9001,
    level: "P1",
    category: "rebalance",
    title: "有一笔交易待确认",
    body: "请在今天内处理。",
    source_type: "allocation_deviation",
    source_key: "000300",
    is_read: false,
    created_at: "2026-12-09T22:45:00",
    read_at: null,
    kind: "todo",
    action_label: "去对账",
    action_path: "/asset/reconcile",
    collapse_count: 1,
    expired: false
  },
  {
    id: 9002,
    level: "P1",
    category: "strategy",
    title: "趋势跟踪：沪深300 跌破长期线",
    body: "单位净值跌破 60 日线。",
    source_type: "strategy_signal",
    source_key: "000300:trend_following",
    is_read: false,
    created_at: "2026-12-09T22:45:00",
    read_at: null,
    kind: "fyi",
    action_label: "去策略配置",
    action_path: "/asset/strategies?symbol=000300&strategy=trend_following",
    collapse_count: 3,
    expired: false
  },
  {
    id: 9003,
    level: "P2",
    category: "strategy",
    title: "波段交易：易方达中小盘 跌破短期线",
    body: "单位净值跌破 20 日线。",
    source_type: "strategy_signal",
    source_key: "110020:swing",
    is_read: false,
    created_at: "2026-12-08T22:45:00",
    read_at: null,
    kind: "fyi",
    action_label: "去策略配置",
    action_path: "/asset/strategies?symbol=110020&strategy=swing",
    collapse_count: 1,
    expired: false
  },
  {
    id: 9004,
    level: "P2",
    category: "system",
    title: "旧消息",
    body: "已经读过。",
    source_type: "system",
    source_key: null,
    is_read: true,
    created_at: "2026-12-01T08:00:00",
    read_at: "2026-12-01T09:00:00",
    kind: "fyi",
    action_label: "",
    action_path: null,
    collapse_count: 1,
    expired: false
  }
];

const NOTICE_LIST = {
  items: NOTICE_ITEMS,
  total: NOTICE_ITEMS.length,
  unread_count: 2,
  counts: { todo: 1, fyi: 2, archive: 1 },
  banner: null
};

type DiagnosisMode = "ok" | "fail" | "empty" | "nosignal";

interface StubHandle {
  state: { diagnosis: DiagnosisMode };
  state_: { todo: number };
  readAllCalls: number;
  markedIds: number[];
}

/**
 * 默认返回 `ok` + 有待办；`counts` 由 `todo` 参数派生，保证分段标签与 `counts` 一致。
 */
async function stubApi(
  page: Page,
  opts: { diagnosis?: DiagnosisMode; todo?: number } = {}
): Promise<StubHandle> {
  const handle: StubHandle = {
    state: { diagnosis: opts.diagnosis ?? "ok" },
    state_: { todo: opts.todo ?? 1 },
    readAllCalls: 0,
    markedIds: []
  };

  await page.route(API_ROUTE, route => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    const method = req.method();
    const json = (data: unknown) =>
      route.fulfill({ json: { data, message: "ok", error_code: 0 } });

    if (path === "/api/notifications/" && method === "GET") {
      const todo = handle.state_.todo;
      const items =
        todo > 0
          ? NOTICE_ITEMS
          : NOTICE_ITEMS.filter(item => item.kind !== "todo");
      return json({
        ...NOTICE_LIST,
        items,
        total: items.length,
        counts: { todo, fyi: 2, archive: 1 }
      });
    }
    if (path === "/api/notifications/unread-count/") {
      return json({ unread_count: 2 });
    }
    if (path === "/api/notifications/read-all/" && method === "POST") {
      handle.readAllCalls += 1;
      return json({ marked: 2 });
    }
    const readMatch = /^\/api\/notifications\/(\d+)\/read\/$/.exec(path);
    if (readMatch && method === "PATCH") {
      const id = Number(readMatch[1]);
      handle.markedIds.push(id);
      return json({ id, is_read: true });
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
    // 兜底：没打桩的接口一律 404（与全仓既有 spec 同款，避免「假 200」掩盖缺口）
    return route.fulfill({
      status: 404,
      json: { data: null, message: "e2e 未打桩", error_code: 40400 }
    });
  });

  return handle;
}

const block = (page: Page) => page.locator(".notice-signal");
const segments = (page: Page) => page.locator(".notice-page__segments");

test.describe.configure({ mode: "serial" });

test.describe("消息中心 · 当前策略信号区块", () => {
  test.beforeEach(async ({ context, baseURL }) => {
    await injectSupabaseSession(context, baseURL!);
  });

  test("位于分段之前、只取 5 条并提示另有 2 条、不参与分段计数", async ({
    page
  }) => {
    test.setTimeout(240_000);
    await stubApi(page);
    await page.goto("/#/notifications", { waitUntil: "commit" });

    const card = block(page);
    await expect(card).toBeVisible({ timeout: 120_000 });
    await expect(card).toContainText("当前策略信号");
    await expect(card.locator(".notice-signal__row")).toHaveCount(5);
    await expect(card.locator(".notice-signal__more")).toHaveText("另有 2 条");

    // 第一条 = 排序优先级最高的：sell + 较新日期（见 SIGNAL_ORDER / 时间倒序）
    const first = card.locator(".notice-signal__row").first();
    await expect(first).toContainText("沪深300");
    await expect(first).toContainText("趋势跟踪");
    await expect(first).toContainText("跌破长期线");
    await expect(first).toContainText("12-09");

    // 位置：区块在分段控制器之前（DOM 顺序，不是靠视觉巧合）
    const follows = await page.evaluate(() => {
      const sig = document.querySelector(".notice-signal")!;
      const seg = document.querySelector(".notice-page__segments")!;
      return Boolean(
        sig.compareDocumentPosition(seg) & Node.DOCUMENT_POSITION_FOLLOWING
      );
    });
    expect(follows).toBe(true);

    // 分段计数只来自消息接口的 counts，不被信号条数污染
    await expect(segments(page)).toContainText("待办 1");
    await expect(segments(page)).toContainText("提醒 2");
    await expect(segments(page)).toContainText("归档 1");
  });

  test("点信号行：落到产品详情并带 ?section=signal&strategy=", async ({
    page
  }) => {
    test.setTimeout(240_000);
    await stubApi(page);
    await page.goto("/#/notifications", { waitUntil: "commit" });

    const row = block(page).locator(".notice-signal__row").first();
    await expect(row).toBeVisible({ timeout: 120_000 });
    await row.click();

    await expect(page).toHaveURL(
      /#\/fund\/000300\?section=signal&strategy=trend_following/
    );
  });

  test("诊断失败：显式报错 + 重试，不伪装成空态", async ({ page }) => {
    test.setTimeout(240_000);
    const stub = await stubApi(page, { diagnosis: "fail" });
    await page.goto("/#/notifications", { waitUntil: "commit" });

    const card = block(page);
    await expect(card.getByRole("alert")).toContainText("暂时取不到策略信号", {
      timeout: 120_000
    });
    // 失败态绝不能出现空态文案（「空」与「没拿到」是两件事）
    await expect(card).not.toContainText("当前没有触发中的信号");
    await expect(card).not.toContainText("还没有可诊断的持仓");

    // 重试后恢复：先翻转桩再点重试
    stub.state.diagnosis = "ok";
    await card.getByRole("button", { name: "重试" }).click();
    await expect(card.locator(".notice-signal__row")).toHaveCount(5);
    await expect(card.getByRole("alert")).toHaveCount(0);
  });

  test("空态：没有可诊断的持仓", async ({ page }) => {
    test.setTimeout(240_000);
    await stubApi(page, { diagnosis: "empty" });
    await page.goto("/#/notifications", { waitUntil: "commit" });

    await expect(block(page).locator(".notice-signal__empty")).toContainText(
      "还没有可诊断的持仓",
      { timeout: 120_000 }
    );
  });

  test("空态：有持仓但全部 watch（只过滤不报错）", async ({ page }) => {
    test.setTimeout(240_000);
    await stubApi(page, { diagnosis: "nosignal" });
    await page.goto("/#/notifications", { waitUntil: "commit" });

    await expect(block(page).locator(".notice-signal__empty")).toContainText(
      "当前没有触发中的信号",
      { timeout: 120_000 }
    );
  });
});

test.describe("消息中心 · 列表 UI（notifications-ia §7.3 / §8）", () => {
  test.beforeEach(async ({ context, baseURL }) => {
    await injectSupabaseSession(context, baseURL!);
  });

  test("焦点行 2px 竖条、折叠写「已折叠 n 次」、行内只留「标为已读」", async ({
    page
  }) => {
    test.setTimeout(240_000);
    await stubApi(page);
    await page.goto("/#/notifications?focus=9002", { waitUntil: "commit" });

    const row = page.locator("#notice-row-9002");
    await expect(row).toHaveClass(/is-focus/, { timeout: 120_000 });
    // 焦点行左侧 2px 竖条（旧实现是 --brand-100 整块底色）
    const barWidth = await row.evaluate(
      el => getComputedStyle(el, "::before").width
    );
    expect(barWidth).toBe("2px");

    // 折叠后缀：已折叠 {n} 次（旧实现是 +n）
    await expect(row.locator(".notice-row__fold")).toHaveText("已折叠 3 次");

    // 行内只保留「标为已读」：仅 fyi 未读有
    await expect(row.getByRole("button", { name: "标为已读" })).toHaveCount(1);
    // 后端没有标未读端点 ⇒ 不得出现「标为未读」或「⋯」假控件
    await expect(page.getByText("标为未读")).toHaveCount(0);
    await expect(
      page.locator(".notice-row button", { hasText: "⋯" })
    ).toHaveCount(0);

    // 待办行没有「标为已读」（待办没有已读终态）
    await segments(page).getByText("待办 1").click();
    const todoRow = page.locator("#notice-row-9001");
    await expect(todoRow).toBeVisible();
    await expect(todoRow.getByRole("button", { name: "标为已读" })).toHaveCount(
      0
    );
  });

  test("行内「标为已读」：只打单条 PATCH，且提醒从未读段移走", async ({
    page
  }) => {
    test.setTimeout(240_000);
    const stub = await stubApi(page);
    await page.goto("/#/notifications", { waitUntil: "commit" });

    // 默认落在待办段（todoCount > 0），切到提醒段才能看到 9002
    await expect(segments(page)).toBeVisible({ timeout: 120_000 });
    await segments(page).getByText("提醒 2").click();

    const row = page.locator("#notice-row-9002");
    await expect(row).toBeVisible();
    await row.hover();
    await row.getByRole("button", { name: "标为已读" }).click();

    await expect(page.locator("#notice-row-9002")).toHaveCount(0);
    // 行消失是乐观更新（先改本地再打接口），PATCH 可能仍在途中——等它落到桩上再断言。
    await expect.poll(() => stub.markedIds.includes(9002)).toBe(true);
    // 单条已读不是批量已读
    expect(stub.readAllCalls).toBe(0);
  });

  test("全部已读：按钮带条数、确认分层、成功后显式回执", async ({ page }) => {
    test.setTimeout(240_000);
    const stub = await stubApi(page);
    await page.goto("/#/notifications", { waitUntil: "commit" });

    const action = page.getByRole("button", { name: /全部已读 \d+/ });
    await expect(action).toHaveText("全部已读 2", { timeout: 120_000 });
    await action.click();

    const box = page.locator(".el-message-box");
    await expect(box).toBeVisible();
    await expect(box.locator(".el-message-box__title")).toHaveText(
      "全部标为已读"
    );
    await expect(box.locator(".el-message-box__message")).toContainText(
      "清掉 2 条提醒。"
    );
    await expect(box.locator(".el-message-box__message")).toContainText(
      "1 件事待办不会被动。"
    );
    await box.getByRole("button", { name: "清掉提醒" }).click();

    await expect(page.locator(".el-message")).toContainText("已标为已读");
    expect(stub.readAllCalls).toBe(1);
  });

  test("无待办时：确认正文不出现「待办不会被动」", async ({ page }) => {
    test.setTimeout(240_000);
    await stubApi(page, { todo: 0 });
    await page.goto("/#/notifications", { waitUntil: "commit" });

    const action = page.getByRole("button", { name: /全部已读 \d+/ });
    await expect(action).toHaveText("全部已读 2", { timeout: 120_000 });
    await action.click();

    const box = page.locator(".el-message-box");
    await expect(box).toBeVisible();
    await expect(box.locator(".el-message-box__message")).toContainText(
      "清掉 2 条提醒。"
    );
    await expect(box.locator(".el-message-box__message")).not.toContainText(
      "不会被动"
    );
  });
});
