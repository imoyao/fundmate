import { expect, test } from "./fixtures/test";
import { stubCapabilities } from "./support/capabilities";
import { injectSupabaseSession } from "./support/session";

/**
 * 历史会话（2026-11 形态：≥lg 常驻左栏 / 窄屏抽屉）。
 *
 * 与 agent-chat.spec.ts 同因 mock：本仓 E2E 取舍是「不依赖后端」（见
 * playwright.config.ts）。这里验证**前端**接线：
 * - 桌面端左栏可展开，展开即拉列表（不再有「展开才请求」这回事）；
 * - 窄屏左栏**不挂载**（v-if，不是 CSS 隐藏），所以仍然零请求；点页头「历史」开抽屉；
 * - 点击条目回放原文、抽屉自动收起；新对话复位。
 * 端点真实行为由 backend/tests/domains/test_agent_sessions.py 覆盖。
 *
 * ⚠️ 2026-12-19 口径变化：左栏默认形态改为**随视口自适应**（`useAgentRail`）——
 * <2xl(1536) 默认收起、≥2xl 默认展开，用户显式点过之后才以他的选择为准。
 * 故本文件里 1080/1280/1440 三档都必须先点「会话记录」把左栏展开，再断言内容；
 * 收起态的「零请求」也顺带成了断言（v-if 不挂载 ⇒ 一次列表请求都不发）。
 */

/** 列表信封：分页家规 {data,total,page,per_page}；preview 故意避开示例问题文案，避免定位歧义。
 * title（2026-11-23 起）= 首条用户输入；与 preview 不同源的条目会渲染成「标题 + 结尾」两行，
 * 相同则只渲染一行——两种形态都要有用例数据，否则模板里的 v-if 永远不会被检出。 */
const listEnvelope = {
  data: [
    {
      session_id: "sess-hist-1",
      title: "核对白酒持仓成本",
      goal: "分析账户收益",
      preview: "核对白酒持仓成本与浮亏",
      turn_count: 2,
      created_at: "2026-09-26T10:00:00+08:00",
      updated_at: "2026-09-26T10:05:00+08:00"
    },
    {
      session_id: "sess-hist-2",
      title: "9 月定投扣款是否到账",
      goal: "分析账户收益",
      preview: "9 月定投扣款是否到账",
      turn_count: 1,
      created_at: "2026-09-25T09:00:00+08:00",
      updated_at: "2026-09-25T09:01:00+08:00"
    }
  ],
  total: 2,
  page: 1,
  per_page: 50,
  message: "ok"
};

/** 详情信封：messages 原文轮次，点击条目后应按序还原成聊天气泡 */
const detailEnvelope = {
  data: {
    session_id: "sess-hist-1",
    title: "核对白酒持仓成本",
    goal: "分析账户收益",
    turn_count: 2,
    created_at: "2026-09-26T10:00:00+08:00",
    updated_at: "2026-09-26T10:05:00+08:00",
    messages: [
      {
        user: "核对白酒持仓成本与浮亏",
        assistant: "持仓成本 15200.00 元，当前浮亏 8.4%。"
      },
      {
        user: "那要是按半年算呢？",
        assistant: "近半年该标的回撤 11.2%，跑输基准。"
      }
    ]
  },
  message: "ok"
};

test.describe("历史会话（常驻左栏 / 窄屏抽屉）", () => {
  // 能力目录自 #3743 起是后端单一真源，E2E 不带后端 ⇒ 不打桩时空态目录恒空
  // （「新对话」回空态、删除会话后回落空态两处断言都依赖它）。
  test.beforeEach(async ({ page }) => {
    await stubCapabilities(page);
  });

  test("桌面 <2xl：默认收起（零请求）→ 点会话记录展开即加载 → 点击回放 → 新对话复位", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);

    let listCalls = 0;
    // 详情与列表端点用不同正则（列表带 query，详情带 id），互不串
    await page.route(
      /\/api\/agent\/sessions\/sess-hist-1\/?(?:\?.*)?$/,
      async route => {
        await route.fulfill({ json: detailEnvelope });
      }
    );
    await page.route(/\/api\/agent\/sessions\/?(?:\?.*)?$/, async route => {
      listCalls += 1;
      await route.fulfill({ json: listEnvelope });
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/#/agent/chat");
    await expect(page).toHaveURL(/#\/agent\/chat/);

    // <2xl 默认收起（2026-12-19 自适应口径）：左栏不挂载 ⇒ 一条列表请求都不发
    const rail = page.locator(".agent-rail");
    await expect(rail).toHaveCount(0);
    expect(listCalls).toBe(0);

    // 点页头「会话记录」展开左栏 → 列表请求首屏发出
    await page.getByRole("button", { name: "会话记录", exact: true }).click();
    await expect(rail).toBeVisible();
    await expect(rail.getByText("历史会话", { exact: true })).toBeVisible();
    await expect(page.getByText("核对白酒持仓成本与浮亏")).toBeVisible();
    await expect(page.getByText("9 月定投扣款是否到账")).toBeVisible();
    await expect(page.getByText("2 条")).toBeVisible();
    expect(listCalls).toBe(1);

    // 点击条目：拉详情回放（用户 + 助手原文都上屏）
    await page.getByTitle("核对白酒持仓成本与浮亏").click();
    await expect(
      page.getByText("持仓成本 15200.00 元，当前浮亏 8.4%。")
    ).toBeVisible();
    await expect(
      page.getByText("近半年该标的回撤 11.2%，跑输基准。")
    ).toBeVisible();

    // 新对话：清空回空态（会话 id 与消息列表一起复位）
    await page.getByRole("button", { name: "新对话" }).click();
    await expect(
      page.locator('[data-region="agent-capabilities"]')
    ).toBeVisible();
    await expect(
      page.getByText("近半年该标的回撤 11.2%，跑输基准。")
    ).toHaveCount(0);

    // 截图留档（面试演示素材；test-results/ 已 gitignore）
    await page.screenshot({
      path: "test-results/agent-history-panel.png"
    });
  });

  test("窄屏：左栏不挂载（零请求）→ 点历史开抽屉 → 选完自动收起", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);

    let listCalls = 0;
    await page.route(
      /\/api\/agent\/sessions\/sess-hist-1\/?(?:\?.*)?$/,
      async route => {
        await route.fulfill({ json: detailEnvelope });
      }
    );
    await page.route(/\/api\/agent\/sessions\/?(?:\?.*)?$/, async route => {
      listCalls += 1;
      await route.fulfill({ json: listEnvelope });
    });

    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto("/#/agent/chat");
    await expect(page).toHaveURL(/#\/agent\/chat/);

    // v-if 而非 CSS 隐藏：窄屏连节点都不该存在，列表请求一次都不发
    await expect(page.locator(".agent-rail")).toHaveCount(0);
    await expect(page.getByText("历史会话", { exact: true })).toHaveCount(0);
    expect(listCalls).toBe(0);

    // 抽屉打开才挂载 → 此时才发一次列表请求
    // exact 必写：能力目录里「自选与净值」的 hint 含「基金历史净值」，模糊匹配会命中两个按钮
    await page.getByRole("button", { name: "会话记录", exact: true }).click();
    await expect(page.getByText("历史会话", { exact: true })).toBeVisible();
    await expect(page.getByText("核对白酒持仓成本与浮亏")).toBeVisible();
    expect(listCalls).toBe(1);

    // 选条目：回放并自动收起抽屉（否则用户回不到对话本身）
    await page.getByTitle("核对白酒持仓成本与浮亏").click();
    await expect(
      page.getByText("持仓成本 15200.00 元，当前浮亏 8.4%。")
    ).toBeVisible();
    await expect(page.getByText("历史会话", { exact: true })).toHaveCount(0);
  });

  test("桌面：搜索框只把关键词作为 q 下发，清空即回全量", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);

    // 记下每次列表请求的 q（未带 = 空串），用来断言「防抖后只发一次」与「参数名是 q」
    const queries: string[] = [];
    await page.route(/\/api\/agent\/sessions\/?(?:\?.*)?$/, async route => {
      const q = new URL(route.request().url()).searchParams.get("q") ?? "";
      queries.push(q);
      await route.fulfill({
        json: q
          ? { ...listEnvelope, data: listEnvelope.data.slice(0, 1), total: 1 }
          : listEnvelope
      });
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/#/agent/chat");

    // <2xl 默认收起：搜索框在左栏里，先展开
    await page.getByRole("button", { name: "会话记录", exact: true }).click();
    await expect(page.getByText("2 条")).toBeVisible();

    await page.getByLabel("搜索历史会话").fill("白酒");
    await expect(page.getByText("1 条")).toBeVisible();
    // 命中项留下、未命中项消失（过滤发生在服务端，前端不再自己筛）
    await expect(page.getByText("核对白酒持仓成本与浮亏")).toBeVisible();
    await expect(page.getByText("9 月定投扣款是否到账")).toHaveCount(0);
    // 防抖生效：连打字不会一个字一发（fill 一次 = 一次输入事件，故只应出现一次带 q 的请求）
    expect(queries.filter(Boolean)).toEqual(["白酒"]);

    await page.getByLabel("搜索历史会话").fill("");
    await expect(page.getByText("2 条")).toBeVisible();

    await page.screenshot({
      path: "test-results/agent-history-search.png"
    });
  });

  /**
   * 赞踩读回（#3758 读回，2026-12-19 用户「加上」）。
   *
   * 判据两条：
   * 1. 点击历史条目回放时，按 `session_id` 读回一次表态，按钮**预先亮着**（刷新 / 重进
   *    会话后不再是「未表态」而库里其实有那一行）；
   * 2. 撤销发出的 `message_id` 是**服务端消息 id**（详情 `messages[].id`），不是本地
   *    渲染 id —— 本地 id 每次回放都重新发一个，拿它当键「读回」就永远对不上。
   */
  test("赞踩读回：重进历史会话按钮照旧亮着，撤销按服务端消息 id 发", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);

    const detailWithIds = {
      data: {
        ...detailEnvelope.data,
        session_id: "sess-hist-fb",
        messages: [
          {
            id: "m-hist-1",
            user: "核对白酒持仓成本与浮亏",
            assistant: "持仓成本 15200.00 元，当前浮亏 8.4%。"
          }
        ]
      },
      message: "ok"
    };
    const readbacks: string[] = [];
    const withdraws: string[] = [];

    await page.route(/\/api\/agent\/feedback\/?(?:\?.*)?$/, async route => {
      const req = route.request();
      const url = new URL(req.url());
      if (req.method() === "GET") {
        readbacks.push(url.searchParams.get("session_id") ?? "");
        await route.fulfill({
          json: {
            data: {
              session_id: "sess-hist-fb",
              ratings: { "m-hist-1": "dislike" }
            },
            message: "ok"
          }
        });
        return;
      }
      if (req.method() === "DELETE") {
        withdraws.push(url.searchParams.get("message_id") ?? "");
        await route.fulfill({
          json: {
            data: { message_id: "m-hist-1", withdrawn: true },
            message: "ok"
          }
        });
        return;
      }
      await route.fulfill({ json: { data: {}, message: "ok" } });
    });
    await page.route(
      /\/api\/agent\/sessions\/sess-hist-fb\/?(?:\?.*)?$/,
      async route => {
        await route.fulfill({ json: detailWithIds });
      }
    );
    await page.route(/\/api\/agent\/sessions\/?(?:\?.*)?$/, async route => {
      await route.fulfill({
        json: {
          ...listEnvelope,
          data: [
            {
              ...listEnvelope.data[0],
              session_id: "sess-hist-fb"
            }
          ],
          total: 1
        }
      });
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/#/agent/chat");
    await page.getByTitle("核对白酒持仓成本与浮亏").click();
    await expect(
      page.getByText("持仓成本 15200.00 元，当前浮亏 8.4%。")
    ).toBeVisible();

    // ① 读回按 session_id 发起，且按钮预先置亮（点踩）
    await expect.poll(() => readbacks).toEqual(["sess-hist-fb"]);
    const dislike = page.locator(
      '.msg--assistant [data-action="feedback-dislike"]'
    );
    const like = page.locator('.msg--assistant [data-action="feedback-like"]');
    await expect(dislike).toHaveAttribute("aria-pressed", "true");
    await expect(dislike).toHaveAttribute("aria-label", "已点踩");
    await expect(like).toHaveAttribute("aria-pressed", "false");

    // ② 再点一次撤销：DELETE 带的是服务端消息 id，不是本地渲染 id
    await dislike.click();
    await expect(dislike).toHaveAttribute("aria-pressed", "false");
    await expect.poll(() => withdraws).toEqual(["m-hist-1"]);
  });

  /**
   * 左栏可收起（2026-11 反馈：常驻栏吃掉 232px，用户要能收起来）。
   *
   * 判据是「节点消失」而不是「宽度归零」：宽度为 0 的栏里那串 button 仍在 Tab 序里，
   * 键盘用户会掉进一个看不见的区域——所以用 v-if，不是 CSS 折叠。
   *
   * 视口取 1600（≥2xl）：这是**默认展开**的一档，才谈得上「收起 → 再点恢复」。
   * <2xl 的默认收起 + 点开，由本文件第一条用例覆盖。
   */
  test("桌面 ≥2xl：默认展开 → 收起 → aria-expanded 跟随 → 再点恢复", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);

    await page.route(/\/api\/agent\/sessions\/?(?:\?.*)?$/, async route => {
      await route.fulfill({ json: listEnvelope });
    });

    await page.setViewportSize({ width: 1600, height: 900 });
    await page.goto("/#/agent/chat");

    const rail = page.locator(".agent-rail");
    const toggle = page.getByRole("button", {
      name: "会话记录",
      exact: true
    });

    // ≥2xl 默认展开：列表在、按钮报 true
    await expect(rail).toBeVisible();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");

    // 收起：节点移除 + 按钮报 false
    await toggle.click();
    await expect(rail).toHaveCount(0);
    await expect(toggle).toHaveAttribute("aria-expanded", "false");

    // 再点恢复（状态是一次切换，不是单向关闭）
    await toggle.click();
    await expect(rail).toBeVisible();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
  });

  /**
   * 删除会话（2026-11 用户反馈「历史记录无法删除」）。
   *
   * 判据三层：
   * 1. 条目上有删除入口，且二次确认说清「不可恢复」；
   * 2. 确认后条目消失、计数减 1（列表以服务端为准，这里让 mock 也跟着删）；
   * 3. **删的正是当前会话**时回落空态——否则输入框还挂在一条已不存在的会话上。
   */
  test("删除会话：二次确认 → 条目消失 → 删当前会话则回落空态", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);

    // mock 的列表要跟着删除走：删除成功后父级会 +refreshToken 重拉，
    // 若 mock 恒定返回两条，刚删的条目会被重新拉回来（真实后端不会）
    let current = [...listEnvelope.data];
    const deleted: string[] = [];

    await page.route(
      /\/api\/agent\/sessions\/sess-hist-1\/?(?:\?.*)?$/,
      async route => {
        if (route.request().method() === "DELETE") {
          deleted.push("sess-hist-1");
          current = current.filter(it => it.session_id !== "sess-hist-1");
          await route.fulfill({
            json: {
              data: { session_id: "sess-hist-1", deleted: true },
              message: "ok"
            }
          });
          return;
        }
        await route.fulfill({ json: detailEnvelope });
      }
    );
    await page.route(/\/api\/agent\/sessions\/?(?:\?.*)?$/, async route => {
      await route.fulfill({
        json: { ...listEnvelope, data: current, total: current.length }
      });
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/#/agent/chat");

    const rail = page.locator(".agent-rail");
    // <2xl 默认收起：先点开会话记录（列表在左栏里）
    await page.getByRole("button", { name: "会话记录", exact: true }).click();
    await expect(rail.getByText("核对白酒持仓成本与浮亏")).toBeVisible();

    // 先回放这一条，让它成为「当前会话」——只有删当前会话才走回落分支
    await page.getByTitle("核对白酒持仓成本与浮亏").click();
    await expect(
      page.getByText("持仓成本 15200.00 元，当前浮亏 8.4%。")
    ).toBeVisible();

    const row = rail
      .locator(".session-history__row")
      .filter({ hasText: "核对白酒持仓成本" });
    await row.hover();
    await row.getByRole("button", { name: /^删除会话：/ }).click();

    await expect(
      page.getByText("「核对白酒持仓成本」的对话记录将永久删除，无法恢复。")
    ).toBeVisible();
    await page.getByRole("button", { name: "删除", exact: true }).click();

    await expect(row).toHaveCount(0);
    await expect(rail.getByText("1 条")).toBeVisible();
    // 回落空态：能力目录回来了，说明消息与会话 id 一起清掉了
    await expect(
      page.locator('[data-region="agent-capabilities"]')
    ).toBeVisible();
    expect(deleted).toEqual(["sess-hist-1"]);
  });

  /**
   * 超长会话标题不得撑宽左栏（2026-12-03 用户真机：左栏被顶到 1000+、对话列压成 0）。
   *
   * 形态是**数据驱动**的：本地短标题看不出来，攒了十几条长提问后才炸。根因是 flex
   * 子项的 `min-width` 默认 `auto`（= 不得窄于 min-content），而会话标题是
   * `white-space: nowrap` ⇒ min-content 就是整行题目的宽度。
   *
   * 判据钉「左栏宽度 == 令牌 --agent-rail-w」而不是某个像素值：换令牌时用例自动跟着走；
   * 再补两条旁证（标题真的走 ellipsis 截断、对话列仍占多数宽度），避免「左栏没撑开
   * 但内容整体溢出」也算过。
   */
  test("桌面：超长标题不得撑宽左栏，对话列仍占多数宽度", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);

    const LONG_TITLE =
      "我近 3 个月的持仓收益如何？哪一个亏得最多？针对亏得最多的那个产品，" +
      "给我一些调仓建议，它亏的原因是什么——是没有跟上市场还是自己出问题了？";
    await page.route(/\/api\/agent\/sessions\/?(?:\?.*)?$/, async route => {
      await route.fulfill({
        json: {
          ...listEnvelope,
          data: [
            {
              ...listEnvelope.data[0],
              title: LONG_TITLE,
              preview: LONG_TITLE
            }
          ],
          total: 1
        }
      });
    });

    await page.setViewportSize({ width: 1080, height: 700 });
    await page.goto("/#/agent/chat");
    const rail = page.locator(".agent-rail");
    // <2xl 默认收起：先点开会话记录，左栏才挂载
    await page.getByRole("button", { name: "会话记录", exact: true }).click();
    await expect(rail).toBeVisible();
    await expect(page.getByText("1 条")).toBeVisible();

    const railWidth = (await rail.boundingBox())!.width;
    const chatWidth = (await page.locator(".chat-column").boundingBox())!.width;
    const token = await page.evaluate(() =>
      parseFloat(
        getComputedStyle(
          document.querySelector(".agent-page")!
        ).getPropertyValue("--agent-rail-w")
      )
    );

    expect(token).toBeGreaterThan(0); // 令牌读不到时下面两条会静默通过，先钉住
    expect(Math.round(railWidth)).toBe(Math.round(token));
    expect(chatWidth).toBeGreaterThan(railWidth * 1.5);

    // 标题必须被 ellipsis 截断，而不是把容器撑开（scrollWidth > clientWidth 即证）
    const clipped = await page
      .locator(".session-history__item-title")
      .first()
      .evaluate(el => el.scrollWidth > el.clientWidth + 1);
    expect(clipped).toBe(true);
  });

  /**
   * 2026-12-18 用户反馈「折叠左栏后两边还留白，对话有效面积不够」。
   * 旧口径岛恒 1188 + 对话列上限 880：rail 撤走后 .chat-column 仍在 1140 的
   * body 里按 880 居中，省下的 232px 变成两侧死区而非对话面积。
   * 判据只量几何：同一视口收起前后比宽度，收起后必须变宽且超过原 880 上限。
   *
   * ⚠️ 2026-12-19 起 <2xl 的**默认**就是收起态，所以顺序改为「先量收起态，
   * 再点开展开态」：量到的仍是同一对状态，只是起点跟默认形态一致。
   * 展开态上限仍按 880 钉（此时挂 --solo 的只有收起态）。
   */
  test("桌面：收起左栏把宽度还给对话列，不是留白", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);
    await page.setViewportSize({ width: 1440, height: 900 });
    // 本用例不关心会话数据，不 mock 列表接口；后端不在本地时 `load` 会一直挂着，
    // 几何量测只需 DOM 就绪（同文件其它用例 mock 了接口才用默认 waitUntil）。
    await page.goto("/#/agent/chat", { waitUntil: "domcontentloaded" });
    // 先等页面真的挂载完（等输入框）：否则 toHaveCount(0) 会在 Vue 还没渲染时
    // 立刻通过，紧接着的 boundingBox() 拿到 null
    await expect(page.getByPlaceholder(/Enter 发送/)).toBeVisible();
    // 1440 < 2xl：默认收起（左栏不挂载）
    await expect(page.locator(".agent-rail")).toHaveCount(0);
    const collapsed = (await page.locator(".chat-column").boundingBox())!.width;

    const toggle = page.getByRole("button", { name: "会话记录", exact: true });
    await toggle.click();
    await expect(page.locator(".agent-rail")).toBeVisible();
    const expanded = (await page.locator(".chat-column").boundingBox())!.width;

    // 收起态必须比展开态更宽、且突破展开态 880 的上限（否则就是被居中留白吃掉）
    expect(expanded).toBeLessThanOrEqual(880);
    expect(collapsed).toBeGreaterThan(expanded);
    expect(collapsed).toBeGreaterThan(880);

    // 再点收起回到默认态：节点移除、宽度回到同一值（复位不是单向）
    await toggle.click();
    await expect(page.locator(".agent-rail")).toHaveCount(0);
    const collapsedAgain = (await page.locator(".chat-column").boundingBox())!
      .width;
    expect(Math.round(collapsedAgain)).toBe(Math.round(collapsed));
  });
});
