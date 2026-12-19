import { expect, test } from "./fixtures/test";
import { stubAgentChat } from "./support/agent-chat";
import {
  MORE_CAP_LABEL,
  PINNED_CAP_KEYS,
  PRIMARY_CAP_KEY,
  stubCapabilities
} from "./support/capabilities";
import { injectSupabaseSession } from "./support/session";

/**
 * 空态能力目录的「分层」契约（2026-11-26 用户反馈「10 个入口权重完全平等」）。
 *
 * 判据只认机器可验的四条：
 * 1. 主入口整行（宽度与目录容器一致）；
 * 2. 常用位固定 3 项，默认顺序 = 组合收益 / 持仓盈亏明细 / 市场温度；
 * 3. 「更多能力」默认折叠，展开后按粒度分「查我的账 / 查某只基金」两组；
 * 4. 点过某项之后，它进入常用位第一位，且**刷新后仍然在**（localStorage）。
 *
 * 第 4 条是本轮唯一带持久化的新行为，不能只靠「看着对」——它出问题时表现为
 * 「排序偶尔不变」，肉眼几乎不可复现。
 *
 * ⚠️ 2026-12-19：能力清单自 `#3743` 起是后端单一真源，E2E 不带后端 ⇒ 必须
 * 用 `stubCapabilities` 给 `GET /api/agent/capabilities/` 打桩，否则目录恒空
 * （此前这批用例自 12-18 起在 nightly 连红）。桩数据见 `support/capabilities.ts`。
 */

const emptyList = { data: [], total: 0, page: 1, per_page: 50 };

/** 点能力卡会真发一轮请求；给个最小合法响应，避免落到全局错误提示 */
const clarifyTurn = {
  data: {
    type: "clarify",
    content: "请提供 6 位基金代码。",
    missing_params: ["fund_codes"],
    session_id: "sess-cap-1"
  },
  message: "ok"
};

const pinnedCards =
  '[data-region="agent-capabilities"] .chat-hero__grid--pinned .chat-cap';

test("空态能力目录：主入口整行 + 常用 3 项 + 更多能力按粒度分组", async ({
  page,
  context,
  baseURL
}) => {
  await injectSupabaseSession(context, baseURL!);
  await stubCapabilities(page);
  await page.route(/\/api\/agent\/sessions\/?(?:\?.*)?$/, route =>
    route.fulfill({ json: emptyList })
  );

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/agent/chat");

  const hero = page.locator('[data-region="agent-capabilities"]');
  await expect(hero).toBeVisible();

  // 1) 主入口是资产总览，且撑满整行（与目录容器同宽，误差 ≤1px）
  const primary = hero.locator(`[data-cap="${PRIMARY_CAP_KEY}"]`);
  await expect(primary).toBeVisible();
  const widths = await hero.evaluate((el, key) => {
    const self = el.getBoundingClientRect().width;
    const card = el
      .querySelector(`[data-cap="${key}"]`)!
      .getBoundingClientRect().width;
    return { self, card };
  }, PRIMARY_CAP_KEY);
  expect(Math.abs(widths.card - widths.self)).toBeLessThanOrEqual(1);

  // 2) 常用位固定 3 项，默认顺序固定（key 与桩同源，改桩即红）
  await expect(page.locator(pinnedCards)).toHaveCount(3);
  for (const [index, key] of PINNED_CAP_KEYS.entries()) {
    await expect(page.locator(pinnedCards).nth(index)).toHaveAttribute(
      "data-cap",
      key
    );
  }

  // 3) 更多能力默认折叠；展开后两组都在，且 6 项不再出现在常用位
  const more = page.locator("#agent-capability-more");
  await expect(more).toBeHidden();
  await expect(
    hero.getByRole("button", { name: /更多能力（6 项）/ })
  ).toBeVisible();

  await hero.getByRole("button", { name: /更多能力（6 项）/ }).click();
  await expect(more).toBeVisible();
  // 分组名来自后端 GROUP_LABELS（桩里同值），前端只查表渲染
  await expect(more.getByRole("heading", { name: "查我的账" })).toBeVisible();
  await expect(more.getByRole("heading", { name: "查某只基金" })).toBeVisible();
  // 粒度分组真的生效：4 项账户级 + 2 项基金级
  await expect(more.locator(".chat-cap")).toHaveCount(6);
});

test("常用位记住最近点击：点过的进首位，刷新后仍在", async ({
  page,
  context,
  baseURL
}) => {
  await injectSupabaseSession(context, baseURL!);
  await stubCapabilities(page);
  // 点能力卡会真发一轮请求：走流式主路径的桩，回 clarify 信封（见 support/agent-chat.ts）
  await stubAgentChat(page, { turns: [clarifyTurn.data] });
  await page.route(/\/api\/agent\/sessions\/?(?:\?.*)?$/, route =>
    route.fulfill({ json: emptyList })
  );

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/agent/chat");

  const hero = page.locator('[data-region="agent-capabilities"]');
  await hero.getByRole("button", { name: /更多能力（6 项）/ }).click();
  await page
    .locator("#agent-capability-more")
    .getByRole("button", { name: new RegExp(MORE_CAP_LABEL) })
    .click();

  // 请求回来 → 消息上屏 → 回空态（左栏「新对话」）
  await expect(page.getByText("请提供 6 位基金代码。")).toBeVisible();
  await page.getByRole("button", { name: "新对话" }).click();
  await expect(hero).toBeVisible();

  // 它从「更多」挪进了常用位第一位。注意「更多能力」仍是 6 项：
  // 常用位是**固定 3 槽**，它挤掉的是「市场温度」，总量不变——
  // 所以判据不能数总数，要判「它不在更多区里了」。
  await expect(page.locator(pinnedCards).nth(0)).toContainText(MORE_CAP_LABEL);
  await expect(
    hero.getByRole("button", { name: /更多能力（6 项）/ })
  ).toBeVisible();
  await hero.getByRole("button", { name: /更多能力（6 项）/ }).click();
  await expect(page.locator("#agent-capability-more .chat-cap")).toHaveCount(6);
  await expect(
    page.locator("#agent-capability-more .chat-cap", {
      hasText: MORE_CAP_LABEL
    })
  ).toHaveCount(0);

  // 刷新：localStorage 需要让它跨会话保留，否则「记住」只在本次页面内成立
  await page.reload();
  await expect(page.locator(pinnedCards).nth(0)).toContainText(MORE_CAP_LABEL);
});
