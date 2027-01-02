import { API_ROUTE } from "./support/api-route";
import { expect, test, type Page } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 对比页「准备中」双态空态 + 局部自动刷新（#4305）的 e2e 判据。
 *
 * 为什么必须 e2e：单测能钉住 `useComparePending` 的计时与 `isPendingCell` 的纯函数，
 * 但钉不住「缺数格先出骨架 → 轮询回填后**块级 DOM 原位更新**、且**不整页刷新**、
 * 路由不跳」——那是定时器 × 响应式替换 × SPA 路由的联动，要真浏览器才成立。
 *
 * 刻意设计：
 * 1. 首轮 mock 返回 `pending_keys: [000001]` 且该列指标值为 null，第二轮（轮询）返回
 *    `pending_keys: []` 且指标有值——正向对照：必须先断言骨架真的出现（否则「回填后
 *    出值」在接口一次就返回完成时也恒真）。
 * 2. 「无整页刷新」用三重判据：`framenavigated`/`load` 计数不增、同文档标记变量仍在、
 *    `page.url()` 不变。
 * 3. `pageerror` 为空由 `fixtures/test.ts` 的 auto fixture 兜底（无需在本文件重复声明）。
 * 4. 超时降级用真实时钟等 8s（`page.clock.install` 会暂停定时器/让路由守卫挂起，
 *    见 realtime-polling-lifecycle.spec.ts 的踩坑记录，故不用）。
 */

test.describe.configure({ timeout: 300_000 });

const SYMBOLS = ["110020", "000001"] as const;
/** 本轮派发后台回填的列 key（第二轮清空） */
const PENDING_KEY = SYMBOLS[1];
const FILLED_VALUE = 12.34;

const compareUrl = `/#/compare/fund?symbols=${SYMBOLS.join(",")}`;

/** 对比信封：`pending=true` 时 PENDING_KEY 列指标值全为 null（应显骨架） */
function compareEnvelope(pending: boolean) {
  const valueFor = (symbol: string) =>
    pending && symbol === PENDING_KEY ? null : FILLED_VALUE;
  return {
    data: {
      kind: "fund",
      as_of: "2026-10-24",
      limits: { min: 2, max: 5 },
      basis: "absolute",
      columns: SYMBOLS.map((symbol, i) => ({
        key: symbol,
        name: i === 0 ? "易方达基金A" : "华夏基金B"
      })),
      trend: { range: "1Y", available: false, reason: null, series: [] },
      blocks: [
        {
          key: "returns",
          title: "区间收益",
          layout: "table",
          caveats: [],
          rows: [
            {
              key: "ret_1y",
              label: "近1年",
              unit: "%",
              values: SYMBOLS.map(valueFor),
              verdict: [null, null]
            }
          ]
        }
      ],
      caveats: [],
      pending_keys: pending ? [PENDING_KEY] : []
    },
    message: ""
  };
}

/**
 * 后端桩：`/api/products/compare/` 按调用序号决定首轮 pending / 次轮就绪；
 * 其余 `/api/` 一律 404（本用例不依赖它们，页面自带降级）。
 */
async function stubApis(page: Page, onCompare: () => unknown) {
  await page.route(API_ROUTE, async route => {
    const p = new URL(route.request().url()).pathname;
    if (p === "/api/products/compare/") {
      return route.fulfill({ json: onCompare() });
    }
    return route.fulfill({
      status: 404,
      json: { data: null, message: "e2e 未打桩" }
    });
  });
}

test.describe("对比页「准备中」局部刷新（#4305）", () => {
  test("首屏缺数格先出骨架，轮询回填后块级 DOM 原位出值且不整页刷新、路由不跳", async ({
    context,
    page,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);

    let compareCalls = 0;
    await stubApis(page, () => {
      compareCalls += 1;
      return compareEnvelope(compareCalls === 1);
    });

    // SPA 导航 / 整页加载计数：轮询不得触发任何一次
    let frameNavigations = 0;
    let loadEvents = 0;
    page.on("framenavigated", frame => {
      if (frame === page.mainFrame()) frameNavigations += 1;
    });
    page.on("load", () => {
      loadEvents += 1;
    });

    await page.goto(compareUrl);

    // ── 前提：页面真的渲染出对比表（否则后面的「骨架消失」是空集恒真）──
    await expect(page.locator(".compare-page")).toBeVisible({
      timeout: 150_000
    });
    await expect(page.locator(".compare-table")).toBeVisible({
      timeout: 60_000
    });
    await expect(page.locator(".compare-table tbody tr")).toHaveCount(1);

    // ── 首屏：待准备列（第 2 列）为骨架，非 pending 列已是真值；提示条在 ──
    await expect(page.locator(".compare-cell__pending")).toHaveCount(1);
    await expect(page.locator(".compare-cell__pending")).not.toHaveClass(
      /is-timed-out/
    );
    await expect(page.locator(".compare-page__pending")).toBeVisible();
    await expect(page.locator(".compare-page__pending")).toContainText(
      "部分标的的指标正在后台准备"
    );
    const firstRow = page.locator(".compare-table tbody tr").first();
    await expect(firstRow.locator("td").nth(0)).toContainText("12.34");
    await expect(firstRow.locator("td").nth(1)).not.toContainText("12.34");
    expect(compareCalls).toBe(1);

    // ── 同文档锚点 + 当前 URL：整页 reload 会把标记清掉 / URL 变化 ──
    const urlAtLoad = page.url();
    // framenavigated 对 hash 路由跳转也会自增（首屏 / → 目标路由的守卫跳转已发生过），
    // 所以这里先自由计数、之后只断「轮询期间一次都没涨」；整页 reload 由 load 次数 + 同文档标记兜底。
    expect(loadEvents).toBe(1);
    const navsBeforePoll = frameNavigations;
    await page.evaluate(() => {
      (window as unknown as { __comparePendingMarker?: string })[
        "__comparePendingMarker"
      ] = "alive";
    });

    // ── 轮询（4s 后）回填完成：骨架消失，块级单元格内容原位更新 ──
    await expect(page.locator(".compare-cell__pending")).toHaveCount(0, {
      timeout: 20_000
    });
    await expect(firstRow.locator("td").nth(1)).toContainText("12.34", {
      timeout: 10_000
    });
    // 非 pending 列不受影响；提示条随 pending 清空而收起
    await expect(firstRow.locator("td").nth(0)).toContainText("12.34");
    await expect(page.locator(".compare-page__pending")).toHaveCount(0);
    expect(compareCalls).toBeGreaterThanOrEqual(2);

    // ── 局部刷新判据：轮询期间无任何导航 / 无 reload / 路由未跳 ──
    expect(frameNavigations).toBe(navsBeforePoll);
    expect(loadEvents).toBe(1);
    expect(page.url()).toBe(urlAtLoad);
    const marker = await page.evaluate(
      () =>
        (window as unknown as { __comparePendingMarker?: string })
          .__comparePendingMarker
    );
    expect(marker).toBe("alive");
  });

  test("骨架超时 8s 降级为「准备中」文案，轮询继续（不死骨架、不误判为无数据）", async ({
    context,
    page,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);

    let compareCalls = 0;
    // 始终 pending：模拟后台回填慢于 8s
    await stubApis(page, () => {
      compareCalls += 1;
      return compareEnvelope(true);
    });

    await page.goto(compareUrl);
    await expect(page.locator(".compare-table")).toBeVisible({
      timeout: 150_000
    });

    // 前提：先看到骨架（未超时态）
    const pendingCell = page.locator(".compare-cell__pending");
    await expect(pendingCell).toHaveCount(1);
    await expect(pendingCell).not.toHaveClass(/is-timed-out/);

    // 8s 超时后：同一格换成「准备中」文案 + 超时态类（不再是脉冲骨架）
    await expect(
      page.locator(".compare-cell__pending.is-timed-out")
    ).toHaveText("准备中", { timeout: 20_000 });
    await expect(page.locator(".compare-page__pending")).toBeVisible();

    // 超时只换文案，轮询不停：超时之后仍需继续重拉（封顶 6 次内）
    const callsAtTimeout = compareCalls;
    await expect
      .poll(() => compareCalls, { timeout: 12_000 })
      .toBeGreaterThan(callsAtTimeout);
    expect(page.url()).toContain(compareUrl);
  });
});
