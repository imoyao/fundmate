import { API_ROUTE } from "./support/api-route";
import { expect, test } from "./fixtures/test";
import { stubCapabilities } from "./support/capabilities";
import { injectSupabaseSession } from "./support/session";

/**
 * 流式输出的**可见性**契约（#1756，2026-12-20 用户「压根不对」）。
 *
 * 两条都是「看起来像在跑、其实什么都没显示」的形态，且都不是靠截图才看得出来：
 *
 * 1. **最新内容被 sticky 输入区压住**：`scrollChat()` 用
 *    `bottomRef.scrollIntoView({ block: "end" })`，而锚点 `.chat-bottom` 在滚动
 *    视口里始终「可见」（它在 sticky dock 的**后面**，不是视口之外）⇒ 浏览器判定
 *    无需滚动，`scrollTop` 恒为 0。实测 1440×900：内容溢出 131px，最后一条消息底部
 *    846 > dock 顶 801——答案的后半段直接落在输入区下面。
 * 2. **思考面板一律默认折叠**：深度档首字 20~50s 期间唯一的产出就是思考，却被折在
 *    「查看思考过程 进行中」后面，屏幕上没有任何内容，而页脚还写着「已给出的部分
 *    可以先看」。
 *
 * 判据只量几何与 DOM 状态，不比截图：消息底边 ≤ dock 顶边（不被遮挡）；流未完时
 * 思考区可见；流结束后默认折叠、但仍可手动展开。
 */

/** 一帧 SSE 文本（帧边界是空行） */
function frame(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

const THINKING = "先看持仓，再算收益。".repeat(30);
const BODY = "明细如下。".repeat(200);

/** 一轮流式回答：meta → 多句 thinking → summary/text 块 → turn（与后端契约同序） */
function streamBody(withThinking: boolean): string {
  return (
    frame("meta", { session_id: "sess-reveal" }) +
    (withThinking
      ? frame("thinking", { type: "thinking", text: THINKING })
      : "") +
    frame("block", { type: "summary", text: "组合整体盈利。" }) +
    frame("block", { type: "text", text: BODY }) +
    frame("turn", {
      type: "result",
      content: `【结论】组合整体盈利。\n【明细】${BODY}`,
      blocks: [
        { type: "summary", text: "组合整体盈利。" },
        { type: "text", text: BODY }
      ],
      data: {},
      session_id: "sess-reveal"
    })
  );
}

async function stubStream(
  page: import("playwright").Page,
  withThinking: boolean
): Promise<void> {
  await page.route(/\/api\/agent\/chat\/stream\/$/, route =>
    route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream" },
      body: streamBody(withThinking)
    })
  );
}

test.describe("流式输出可见性（#1756）", () => {
  test.beforeEach(async ({ page }) => {
    await stubCapabilities(page);
  });

  test("回答到达后滚到底：最后一条消息不被贴底输入区遮挡", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);
    // 兜底：除会话列表外一律 404（对账横幅不出现，几何不受它影响）
    await page.route(API_ROUTE, route =>
      route.fulfill({
        status: 404,
        json: { data: null, message: "e2e 未打桩" }
      })
    );
    await stubStream(page, true);

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/#/agent/chat");
    await page.getByPlaceholder(/Enter 发送/).fill("我的持仓现在怎么样？");
    await page.getByRole("button", { name: "发送" }).click();
    await expect(page.locator(".msg--assistant").first()).toBeVisible();
    await page.waitForTimeout(600);

    const geo = await page.evaluate(() => {
      const wrap = document.querySelector(
        ".app-main .el-scrollbar__wrap"
      ) as HTMLElement;
      const dock = document.querySelector(".chat-dock") as HTMLElement;
      const msgs = document.querySelectorAll(".msg--assistant");
      const last = msgs[msgs.length - 1] as HTMLElement;
      const lr = last.getBoundingClientRect();
      const dr = dock.getBoundingClientRect();
      return {
        overflow: wrap.scrollHeight - wrap.clientHeight,
        scrollTop: Math.round(wrap.scrollTop),
        lastBottom: Math.round(lr.bottom),
        dockTop: Math.round(dr.top)
      };
    });

    // 先证这条内容确实超出视口（否则「不被遮挡」是恒真断言）
    expect(geo.overflow).toBeGreaterThan(0);
    // 真的滚下去了（修复前恒为 0）
    expect(geo.scrollTop).toBeGreaterThan(0);
    // 答案完整落在输入区上方
    expect(geo.lastBottom).toBeLessThanOrEqual(geo.dockTop);
  });

  test("思考未结束时不折叠：流式期间思考内容直接可见", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);
    await page.route(API_ROUTE, route =>
      route.fulfill({
        status: 404,
        json: { data: null, message: "e2e 未打桩" }
      })
    );
    // 只发 meta + thinking，**不发 turn**：把「思考还在流」的中间态钉住
    await page.route(/\/api\/agent\/chat\/stream\/$/, route =>
      route.fulfill({
        status: 200,
        headers: { "content-type": "text/event-stream" },
        body:
          frame("meta", { session_id: "sess-thinking" }) +
          frame("thinking", { type: "thinking", text: THINKING })
      })
    );

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/#/agent/chat");
    await page.getByPlaceholder(/Enter 发送/).fill("我的持仓现在怎么样？");
    await page.getByRole("button", { name: "发送" }).click();

    const toggle = page.locator(".think__toggle");
    await expect(toggle).toBeVisible();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    // 展开区真的在 DOM 里可见（不是 v-show 隐藏）
    await expect(page.locator(".think__body")).toBeVisible();
    await expect(page.locator(".think__body")).toContainText("先看持仓");
  });

  test("流结束后思考自动折叠，且手动展开/收起仍然有效", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);
    await page.route(API_ROUTE, route =>
      route.fulfill({
        status: 404,
        json: { data: null, message: "e2e 未打桩" }
      })
    );
    await stubStream(page, true);

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/#/agent/chat");
    await page.getByPlaceholder(/Enter 发送/).fill("我的持仓现在怎么样？");
    await page.getByRole("button", { name: "发送" }).click();
    await expect(page.locator(".msg--assistant").first()).toBeVisible();
    await page.waitForTimeout(600);

    const toggle = page.locator(".think__toggle");
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await expect(page.locator(".think__body")).toBeHidden();

    // 用户点开 → 看到思考全文（结束后折叠是默认值，不是不可展开）
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await expect(page.locator(".think__body")).toBeVisible();
    await expect(page.locator(".think__body")).toContainText("先看持仓");
    // 再点收起
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
  });

  test("快档（无 thinking）不渲染思考面板", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);
    await page.route(API_ROUTE, route =>
      route.fulfill({
        status: 404,
        json: { data: null, message: "e2e 未打桩" }
      })
    );
    await stubStream(page, false);

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/#/agent/chat");
    await page.getByPlaceholder(/Enter 发送/).fill("我的持仓现在怎么样？");
    await page.getByRole("button", { name: "发送" }).click();
    await expect(page.locator(".msg--assistant").first()).toBeVisible();
    await page.waitForTimeout(400);

    await expect(page.locator(".think__toggle")).toHaveCount(0);
  });
});
