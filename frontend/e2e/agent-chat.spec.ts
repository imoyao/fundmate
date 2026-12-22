import { expect, test } from "./fixtures/test";
import { API_ROUTE } from "./support/api-route";
import { createAgentChatStub, stubAgentChat } from "./support/agent-chat";
import { stubCapabilities } from "./support/capabilities";
import { injectSupabaseSession } from "./support/session";

/**
 * 账本精灵对话页三态渲染（#1121 S1-B）。
 *
 * 为什么 mock 而不打真后端：本仓 E2E 的既有取舍是「不依赖后端」（见
 * playwright.config.ts 注释）——三态的**后端真实性**已由 2026-09-26 的本机
 * 真实走查钉过（curl 实抓，见 docs/working-notes/agent-dev-progress-2026-09-26.md
 * 步骤卡 #2）；这里验证的是**前端**对三态信封的渲染与回传链路，必须确定性。
 */

/** clarify 实出样本：后端 run_agent 的 type=clarify 形状（missing_params 随行） */
const clarifyTurn = {
  data: {
    type: "clarify",
    content:
      "请提供您要查询的招商中证白酒对应的6位基金代码，以便我为您查询其最新单位净值。",
    missing_params: ["fund_codes"],
    session_id: "sess-e2e-1"
  },
  message: "ok"
};

/** result 实出样本：自然语言总结 + 扁平标量 data（渲染成指标 chips） */
const resultTurn = {
  data: {
    type: "result",
    content:
      "当前组合价值约68.04万元，累计回报约44.99万元，年化实际收益率约54.6%。",
    data: {
      current_value: "680400.00",
      total_return: "449900.00",
      xirr: "54.63%"
    },
    session_id: "sess-e2e-1"
  },
  message: "ok"
};

/** 轮次闸实出信封（ErrorCode.AGENT_TURN_LIMIT_EXCEEDED = (4001, 429)） */
const turnLimitEnvelope = {
  data: null,
  message: "已超出分析轮次",
  error_code: 4001
};

/** 结构化块实出样本（#1712）：后端 parse_narrative_blocks 的块形状（含行级盈亏表） */
const structuredTurn = {
  data: {
    type: "result",
    content:
      "【结论】组合整体盈利。【明细】持仓盈亏如下。【风险提示】市场波动可能使收益回撤。",
    blocks: [
      { type: "summary", text: "组合整体盈利。" },
      { type: "text", text: "持仓盈亏如下。" },
      {
        type: "table",
        columns: [
          { key: "name", label: "名称", kind: "plain" },
          { key: "pnl", label: "盈亏", kind: "pnl" },
          { key: "pnl_rate", label: "盈亏率(%)", kind: "pnl" }
        ],
        rows: [
          { name: "赚的基金", pnl: 1000.5, pnl_rate: 10.25 },
          { name: "亏的股票", pnl: -200.25, pnl_rate: -5.5 },
          { name: "平的债券", pnl: 0, pnl_rate: 0 }
        ],
        truncated: false
      },
      { type: "risk", text: "市场波动可能使收益回撤。" }
    ],
    data: {},
    // S2：会话状态由服务端持有，响应只下发 session_id（与其他两个样本同形）
    session_id: "sess-e2e-1"
  },
  message: "ok"
};

/** 带用量元数据的 result 样本（#3759）：本轮 1,234 tokens / 会话累计 5,678 tokens */
const usageTurn = {
  data: {
    type: "result",
    content: "【结论】您的净资产为 12,000 元。\n【明细】账户无异常。",
    blocks: [
      { type: "summary", text: "您的净资产为 12,000 元。" },
      { type: "text", text: "账户无异常。" }
    ],
    data: {},
    session_id: "sess-e2e-usage",
    usage: { tokens: 1234, cached: 200 },
    session_tokens: 5678,
    model: "glm-5-2-260617",
    latency_ms: 3210
  },
  message: "ok"
};

test.describe("账本精灵对话页（#1121 S1-B）", () => {
  // 能力目录自 #3743 起是后端单一真源（GET /api/agent/capabilities/），
  // 而本仓 E2E 不带后端 ⇒ 不打桩时空态目录恒空。桩见 support/capabilities.ts。
  test.beforeEach(async ({ page }) => {
    await stubCapabilities(page);
  });

  test("三态渲染：澄清追问 → 结果指标 chips → 错误提示；新对话可清空", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);

    // 按调用序回放 clarify → result，第三轮拿轮次闸信封。走**流式主路径**（SSE 帧）：
    // 只桩非流式端点的话，CI 上没有后端、vite 的 /api 代理回 5xx，前端按设计**不会**
    // 降级（只认 404/405/501）⇒ 一轮都渲染不出来。桩的两种形态见 support/agent-chat.ts。
    await stubAgentChat(page, {
      turns: [clarifyTurn.data, resultTurn.data],
      overflow: { status: 429, json: turnLimitEnvelope }
    });

    await page.goto("/#/agent/chat");
    await expect(page).toHaveURL(/#\/agent\/chat/);

    // FAB 隐藏清单生效（#1775）：/agent 命中 constants/fab.ts 的清单 ⇒ 右下角悬浮控件不可见
    await expect(page.locator(".global-fab")).toBeHidden();

    // 静态路由注册生效：侧边栏菜单出现「账本精灵」（#1703 记录的注册方式）
    await expect(
      page.locator(".sidebar-container").getByText("账本精灵", { exact: true })
    ).toBeVisible();

    // 空态：能力目录（用语义锚定位，别靠「试着问一句」这类会被清理的标语）
    await expect(
      page.locator('[data-region="agent-capabilities"]')
    ).toBeVisible();
    await expect(
      page.locator('[data-action="ask-capability"]').first()
    ).toBeVisible();
    await expect(page.getByText("试着问一句")).toHaveCount(0);

    // 第一轮 → clarify：追问 fund_codes
    await page
      .getByPlaceholder(/Enter 发送/)
      .fill("帮我看看招商中证白酒这只基金现在多少钱一份");
    await page.getByRole("button", { name: "发送" }).click();
    await expect(page.getByText(/6位基金代码/)).toBeVisible();

    // 第二轮 → result：自然语言 + 指标 chips（key 与 value 都渲染）
    await page.getByPlaceholder(/Enter 发送/).fill("我现在持仓总市值是多少？");
    await page.getByRole("button", { name: "发送" }).click();
    await expect(page.getByText("current_value")).toBeVisible();
    await expect(page.getByText("680400.00")).toBeVisible();
    // chips 不染涨跌色（无 --color-rise/fall 类），且内容与 chips 同屏
    await expect(page.getByText(/年化实际收益率约54.6%/)).toBeVisible();

    // 第三轮 → 429 轮次闸：错误信封进聊天气泡（服务提示，而非白屏/静默）
    await page.getByPlaceholder(/Enter 发送/).fill("再来一轮");
    await page.getByRole("button", { name: "发送" }).click();
    await expect(page.getByText("已超出分析轮次")).toBeVisible();
    await expect(page.getByText("服务提示")).toBeVisible();

    // 截图留档（面试演示素材；test-results/ 已 gitignore）
    await page.screenshot({
      path: "test-results/agent-chat-s1b-three-states.png"
    });

    // 新对话清空回空态
    await page.getByRole("button", { name: "新对话" }).click();
    await expect(
      page.locator('[data-region="agent-capabilities"]')
    ).toBeVisible();
    await expect(page.getByText("已超出分析轮次")).toHaveCount(0);
  });

  test("结构化块渲染（#1712）：结论加粗 / 行级盈亏涨红跌绿 / 风险提示弱化", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);
    await stubAgentChat(page, { turns: [structuredTurn.data] });

    await page.goto("/#/agent/chat");
    await page.getByPlaceholder(/Enter 发送/).fill("我的持仓盈亏怎么样？");
    await page.getByRole("button", { name: "发送" }).click();

    // 三类文本块按类渲染（结论 / 明细文本 / 风险提示）
    const summary = page.locator(".msg__block--summary");
    await expect(summary).toHaveText("组合整体盈利。");
    await expect(page.locator(".msg__block--text")).toHaveText(
      "持仓盈亏如下。"
    );
    const risk = page.locator(".msg__block--risk");
    await expect(risk).toHaveText("市场波动可能使收益回撤。");

    // 表格：列头 + 千分位数值
    const table = page.locator(".msg__table");
    await expect(table.locator("thead th")).toHaveText([
      "名称",
      "盈亏",
      "盈亏率(%)"
    ]);
    // 涨红跌绿：正数染 --color-rise-ink，负数染 --color-fall-ink，0 / 名称列不染
    const riseCell = table.locator("td.msg__cell--rise");
    await expect(riseCell).toHaveText(["1,000.50", "10.25"]);
    const fallCell = table.locator("td.msg__cell--fall");
    await expect(fallCell).toHaveText(["-200.25", "-5.50"]);
    // 名称列与 0 值单元格不染涨跌色（定位到第三行盈亏列，避免 0.00 命中两个同值单元格）
    await expect(
      table.locator("tbody tr").first().locator("td").first()
    ).not.toHaveClass(/msg__cell/);
    const zeroPnl = table.locator("tbody tr").nth(2).locator("td").nth(1);
    await expect(zeroPnl).toHaveText("0.00");
    await expect(zeroPnl).not.toHaveClass(/msg__cell/);

    // 原始 content 里的契约标记不外显（结构化态只渲染块，不再整段回显文本）
    await expect(page.getByText(/【结论】/)).toHaveCount(0);
  });

  test("消息复制（#3757）：剪贴板带走结构化答案与指标，用户消息复制原文", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);
    // copyTextToClipboard 走 execCommand；读回剪贴板需要显式授权（Chromium）
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    // Windows 下 execCommand 会把 \n 写成 \r\n；断言统一按 \n 比较，跨平台稳定
    const readClipboard = async (): Promise<string> =>
      (await page.evaluate(() => navigator.clipboard.readText())).replace(
        /\r\n/g,
        "\n"
      );
    await stubAgentChat(page, {
      turns: [{ ...structuredTurn.data, data: { total: "12000" } }]
    });

    await page.goto("/#/agent/chat");
    const question = "我的持仓盈亏怎么样？";
    await page.getByPlaceholder(/Enter 发送/).fill(question);
    await page.getByRole("button", { name: "发送" }).click();
    await expect(page.locator(".msg__table")).toBeVisible();

    const assistant = page.locator(".msg--assistant");
    const copyBtn = assistant.getByRole("button", { name: "复制" });
    await expect(copyBtn).toBeVisible();
    await copyBtn.click();
    // 就地反馈：图标变勾、aria-label 跟着换，不弹 toast
    await expect(
      assistant.getByRole("button", { name: "已复制" })
    ).toBeVisible();

    expect(await readClipboard()).toBe(
      [
        "组合整体盈利。",
        "持仓盈亏如下。",
        "名称\t盈亏\t盈亏率(%)",
        "赚的基金\t1,000.50\t10.25",
        "亏的股票\t-200.25\t-5.50",
        "平的债券\t0.00\t0.00",
        "市场波动可能使收益回撤。",
        "total: 12000"
      ].join("\n")
    );

    // 用户气泡复制的是原文（不带角色标签、不带助手内容）
    await page
      .locator(".msg--user")
      .getByRole("button", { name: "复制" })
      .click();
    expect(await readClipboard()).toBe(question);
  });

  test("发送/停止复合按钮（#1714）：abort 后 UI 即刻回空闲，无错误气泡，可立即再发", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);

    // 第一轮 chat 请求挂起不响应（abort 后 playwright 连接即弃）；之后正常应答
    const chat = createAgentChatStub({
      turns: [clarifyTurn.data],
      hangFirst: true
    });
    await chat.install(page);
    const cancelBodies: Array<Record<string, unknown>> = [];
    await page.route(/\/api\/agent\/chat\/cancel\/?$/, async route => {
      cancelBodies.push(
        route.request().postDataJSON() as Record<string, unknown>
      );
      await route.fulfill({
        json: { data: { session_id: null, turn_id: "x" }, message: "ok" }
      });
    });

    await page.goto("/#/agent/chat");
    await page.getByPlaceholder(/Enter 发送/).fill("第一轮会挂起的提问");
    await page.getByRole("button", { name: "发送" }).click();

    // 复合按钮（#1714 UI 复核）：发送与停止是**同一个**按钮——思考中就地换 aria-label，
    // 页面任何时刻都只有一个「发送 / 停止」按钮，不并排也不换位
    const stopBtn = page.getByRole("button", { name: "停止" });
    await expect(stopBtn).toBeVisible();

    // 思考态气泡（#980 拆分）：`msg--pending` 从模板字面量改为计算值后，
    // 根类名必须与拆分前一致——样式表里 `.msg--pending` 与 `.msg--assistant` 同组，
    // 类名漂移不会让截图变红，只能靠这条断言钉住
    const pendingBubble = page.locator(".msg--pending");
    await expect(pendingBubble).toBeVisible();
    await expect(pendingBubble.locator(".msg__bubble--pending")).toHaveText(
      "分析中"
    );
    await expect(
      page.getByRole("button", { name: /^(发送|停止)$/ })
    ).toHaveCount(1);
    // 思考中不锁输入框：可以先把下一句打好（停止 / 本轮结束后直接发）
    await expect(page.getByPlaceholder(/Enter 发送/)).toBeEnabled();

    // 点停止 → UI 即刻回空闲（同一按钮就地变回「发送」）
    await stopBtn.click();
    await expect(stopBtn).toHaveCount(0);
    await expect(page.getByRole("button", { name: "发送" })).toBeVisible();

    // 首轮也要真的通知服务端（2026-12-01）：此时还没有 session_id，只能按 turn_id
    // 寻址——旧实现 `if (sessionId) agentCancel(...)` 在这里等于什么都不发，服务端
    // 照跑两次模型调用并把整轮落库。断言的是「发了」且「带的是本轮 id」。
    await expect.poll(() => cancelBodies.length).toBe(1);
    const chatBodies = chat.payloads.map(
      p => JSON.parse(p) as Record<string, unknown>
    );
    expect(chatBodies[0].turn_id).toEqual(expect.any(String));
    expect(cancelBodies[0].turn_id).toBe(chatBodies[0].turn_id);
    expect(cancelBodies[0].session_id).toBeUndefined();
    // 停止后有明确反馈（页头 hint）：该轮不留痕迹，不说话会像「点了没反应」
    await expect(page.getByText(/已停止本轮分析/)).toBeVisible();
    // 不弹错误气泡（CanceledError 与超时 / 失败分流；超时文案同为 0 条）
    await expect(page.getByText("请求失败")).toHaveCount(0);
    await expect(page.getByText(/请求超时/)).toHaveCount(0);

    // 幂等：停止后立即正常发送下一轮（服务端该轮从未发生，session 状态干净）
    await page.getByPlaceholder(/Enter 发送/).fill("帮我看下近30天的收益");
    await page.getByRole("button", { name: "发送" }).click();
    await expect(page.getByText(/6位基金代码/)).toBeVisible();
  });

  test("用量展示（#3759）：有 usage 时显示两档数字，无 usage 时整行不渲染", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);
    await stubAgentChat(page, {
      // 第一轮带用量（两档都显示）；第二轮信封没有 usage（老后端 / 零调用轮）
      turns: [
        usageTurn.data,
        { ...structuredTurn.data, session_id: "sess-e2e-2" }
      ]
    });

    await page.goto("/#/agent/chat");
    await page.getByPlaceholder(/Enter 发送/).fill("我的净资产多少？");
    await page.getByRole("button", { name: "发送" }).click();

    // 消息下方小字：本轮 + 本次会话（千分位由 zh-CN 口径给）
    const note = page.locator(".msg__usage");
    await expect(note).toHaveCount(1);
    await expect(note).toHaveText("本轮 1,234 tokens · 本次会话 5,678 tokens");

    // 第二轮无 usage：整行不渲染（**不显示 0**）——仍只有第一条那一个
    await page.getByPlaceholder(/Enter 发送/).fill("再看看持仓盈亏");
    await page.getByRole("button", { name: "发送" }).click();
    await expect(page.locator(".msg__table")).toBeVisible();
    await expect(page.locator(".msg__usage")).toHaveCount(1);
    await expect(page.getByText(/本轮 0 tokens/)).toHaveCount(0);
  });

  test("消息赞踩（#3758）：互斥切换、反馈后即刻回填、再点一次可撤销", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);
    await stubAgentChat(page, { turns: [structuredTurn.data] });

    // 服务端是幂等 upsert：同一条消息只落一行（唯一键 user_id + message_id），
    // 撤销（DELETE ?message_id=）删掉那一行、回到未表态。这里用内存表模拟同一口径，
    // 断言「库里只有一行 / 撤销后真的没了」——前端有没有多发行、两个按钮会不会
    // 同时点亮，都由下面的断言钉住。
    const rows = new Map<string, string>();
    const bodies: Array<Record<string, unknown>> = [];
    const withdraws: string[] = [];
    // 注意：撤销走 `?message_id=…`，page.route 的正则匹配的是**含查询串的完整 URL**，
    // 故末尾要留 `(\?.*)?` 的口子（写成 `/?$` 会让 DELETE 落到 vite 代理上 → 撤销失败）。
    await page.route(/\/api\/agent\/feedback\/?(\?.*)?$/, async route => {
      const method = route.request().method();
      if (method === "DELETE") {
        const messageId = new URL(route.request().url()).searchParams.get(
          "message_id"
        );
        withdraws.push(String(messageId));
        const withdrawn = rows.delete(String(messageId));
        await route.fulfill({
          json: {
            data: { message_id: String(messageId), withdrawn },
            message: "ok"
          }
        });
        return;
      }
      const body = route.request().postDataJSON() as Record<string, unknown>;
      bodies.push(body);
      rows.set(String(body.message_id), String(body.rating));
      await route.fulfill({ json: { data: body, message: "ok" } });
    });

    await page.goto("/#/agent/chat");
    await page.getByPlaceholder(/Enter 发送/).fill("我的持仓盈亏怎么样？");
    await page.getByRole("button", { name: "发送" }).click();
    await expect(page.locator(".msg__table")).toBeVisible();

    const assistant = page.locator(".msg--assistant");
    // 用 data-action 定位而不是可访问名称：表态后 aria-label 会从「有用」变成
    // 「已点赞」，按名称取就不再命中——那变化本身就是「即刻回填」要断言的东西。
    const like = assistant.locator('[data-action="feedback-like"]');
    const dislike = assistant.locator('[data-action="feedback-dislike"]');
    await expect(like).toBeVisible();
    await expect(dislike).toBeVisible();
    // 未表态：两个按钮都不置亮
    await expect(like).toHaveAttribute("aria-pressed", "false");
    await expect(dislike).toHaveAttribute("aria-pressed", "false");

    // 点踩 → 即刻回填（就地变「已点踩」，不弹 toast）
    await dislike.click();
    await expect(dislike).toHaveAttribute("aria-pressed", "true");
    await expect(dislike).toHaveAttribute("aria-label", "已点踩");
    await expect(like).toHaveAttribute("aria-pressed", "false");
    await expect.poll(() => rows.size).toBe(1);
    expect(bodies[0]).toMatchObject({
      session_id: "sess-e2e-1",
      rating: "dislike"
    });
    expect(bodies[0].message_id).toEqual(expect.any(String));

    // 再点赞：互斥切换，服务端仍是同一行（改值，不新增）
    await like.click();
    await expect(like).toHaveAttribute("aria-pressed", "true");
    await expect(like).toHaveAttribute("aria-label", "已点赞");
    await expect(dislike).toHaveAttribute("aria-pressed", "false");
    // 服务端那一行被改成 like（行数不变 ⇒ 是改值不是新增）
    const messageId = String(bodies[0].message_id);
    await expect.poll(() => rows.get(messageId)).toBe("like");
    expect(rows.size).toBe(1);

    // 误点撤销（用户 2026-12-19）：再点一次已置亮的「已点赞」⇒ 回到未表态，
    // 走 DELETE /api/agent/feedback/?message_id=…，服务端那一行被删掉，
    // 而不是「重复提交同一评级」也不再置亮。
    await like.click();
    await expect(like).toHaveAttribute("aria-pressed", "false");
    await expect(like).toHaveAttribute("aria-label", "有用");
    await expect(dislike).toHaveAttribute("aria-pressed", "false");
    await expect.poll(() => withdraws.length).toBe(1);
    expect(withdraws[0]).toBe(messageId);
    await expect.poll(() => rows.size).toBe(0);

    // 撤销后再表态：重新 POST 一条（撤销不是「永久锁死」）
    await dislike.click();
    await expect(dislike).toHaveAttribute("aria-pressed", "true");
    await expect.poll(() => rows.get(messageId)).toBe("dislike");
    expect(bodies).toHaveLength(3);

    // 用户自己的提问不摆赞踩（只评价模型答得好不好）
    await expect(
      page.locator('.msg--user [data-action="feedback-like"]')
    ).toHaveCount(0);
  });
  test("重新生成（#3760）：只对最后一条回答出现，点击后新回答替换、旧回答进历史分支可查看", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);
    const firstAnswer = "第一版回答：组合整体盈利。";
    const secondAnswer = "第二版回答：组合小幅盈利。";
    const stub = createAgentChatStub({
      turns: [
        {
          type: "result",
          content: firstAnswer,
          data: {},
          session_id: "sess-e2e-regen",
          message_id: "m-regen-1"
        },
        // 重新生成：服务端沿用同一个 message_id，并把旧回答放进 variants
        {
          type: "result",
          content: secondAnswer,
          data: {},
          session_id: "sess-e2e-regen",
          message_id: "m-regen-1",
          variants: [firstAnswer]
        }
      ]
    });
    await stub.install(page);

    await page.goto("/#/agent/chat");
    await page.getByPlaceholder(/Enter 发送/).fill("我的持仓盈亏怎么样？");
    await page.getByRole("button", { name: "发送" }).click();
    await expect(page.getByText(firstAnswer)).toBeVisible();

    // 只有最后一条 assistant 才有「重新生成」；用户气泡没有
    await expect(page.getByRole("button", { name: "重新生成" })).toHaveCount(1);
    await expect(
      page.locator(".msg--user").getByRole("button", { name: "重新生成" })
    ).toHaveCount(0);

    await page.getByRole("button", { name: "重新生成" }).click();

    // 新回答就地替换（不新增气泡），提问气泡只有一个
    const assistant = page.locator(".msg--assistant");
    await expect(assistant).toHaveCount(1);
    await expect(assistant.locator(".msg__bubble")).toHaveText(secondAnswer);
    await expect(page.locator(".msg--user")).toHaveCount(1);

    // 旧回答没丢：折叠在「查看历史回答」里（未展开时不可见）
    const oldAnswer = page.locator(".variants__text");
    await expect(oldAnswer).toBeHidden();
    await page.getByRole("button", { name: /查看历史回答/ }).click();
    await expect(oldAnswer).toHaveText(firstAnswer);
    await expect(page.getByText(/1 个旧版本/)).toBeVisible();

    // 请求体贴的是「重新生成」契约：带目标 message_id、message 留空（服务端取原提问）
    const bodies = stub.payloads.map(
      p => JSON.parse(p) as Record<string, unknown>
    );
    expect(bodies).toHaveLength(2);
    expect(bodies[0].regenerate_id).toBeUndefined();
    expect(bodies[1].regenerate_id).toBe("m-regen-1");
    expect(bodies[1].message).toBe("");
  });
  test("重新生成被取消（#3760）：原回答留在界面上，不变成空白也不弹错误气泡", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);
    const answer = "原始回答：组合整体盈利。";
    await stubAgentChat(page, {
      turns: [
        {
          type: "result",
          content: answer,
          data: {},
          session_id: "sess-e2e-regen-cancel",
          message_id: "m-regen-cancel"
        },
        // 取消轮：那轮从未发生（服务端把原回答还回去了），前端不得清空那一条
        {
          type: "cancelled",
          content: "已停止分析。",
          session_id: "sess-e2e-regen-cancel"
        }
      ]
    });

    await page.goto("/#/agent/chat");
    await page.getByPlaceholder(/Enter 发送/).fill("我的持仓盈亏怎么样？");
    await page.getByRole("button", { name: "发送" }).click();
    await expect(page.getByText(answer)).toBeVisible();

    await page.getByRole("button", { name: "重新生成" }).click();

    await expect(page.locator(".msg--assistant")).toHaveCount(1);
    await expect(page.getByText(answer)).toBeVisible();
    await expect(page.getByText(/请求失败/)).toHaveCount(0);
    // 没有历史分支（服务端没归档成功，取消轮不落库）
    await expect(
      page.getByRole("button", { name: /查看历史回答/ })
    ).toHaveCount(0);
  });
});

/**
 * 单轮提问长度上限（2026-12-22 用户反馈「用户一下子输入很多内容，其实也会有成本问题」）。
 *
 * 判据两条，都落在用户看得见的东西上：
 * 1. 粘 3000 字 ⇒ 输入框里的值被截到 2000 个**码点**（不是 3000、也不是 0）；
 * 2. 同时给一次明确提示——**静默截断比不限制更糟**：用户以为发出去了，实际少了一截。
 * 上限值与后端 `AgentChatRequest.message` 的 `max_length` 同值，后端那条由
 * `backend/tests/domains/test_agent_message_limit.py` 钉（两张票各断 2000）。
 */
test.describe("输入长度上限（单轮 2000 字）", () => {
  test("粘超长文本：就地截断到上限并提示一次", async ({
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

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/#/agent/chat");
    const ta = page.locator(".chat-input-pill textarea");
    await expect(ta).toBeVisible();

    await ta.fill("字".repeat(3000));

    // 截断是异步的（v-model → watch 才回写），故用 poll 而不是一次性读
    await expect
      .poll(async () => (await ta.inputValue()).length, { timeout: 5000 })
      .toBe(2000);
    // 提示里带上限数字：改了上限忘了改文案，这里先红
    await expect(page.locator(".el-message").first()).toContainText("2000 字");

    // 上限内正常输入不该被截（判据不能只在「超长就变 2000」上成立——
    // 那样把上限写成 0 也会通过）
    await ta.fill("正常的一句话");
    await expect(ta).toHaveValue("正常的一句话");
  });
});

/**
 * 模型目录收到**异常信封**时输入区不得崩（#3939）。
 *
 * 缺陷形态：`useAgentModels.load()` 把 `/api/agent/models/` 的响应原样赋给 catalog，
 * 而 `AgentModelSelect` 按「free / custom 必填」访问它。本仓 e2e 的兜底桩形状正是
 * `{data: [], total: 0, message: ""}`（见 agent-ask-entry 的 stubApi）⇒ catalog 变成
 * **数组** ⇒ `catalog?.free.models` = `undefined.models` ⇒
 * `TypeError: Cannot read properties of undefined (reading 'models')` ⇒
 * Vue 只 warn、输入区 DOM 冻结（用户打不了字）。
 *
 * 判据两层：① 输入区三件（文字域 / 模型选择器 / 发送）照常可见可用；
 * ② **零 pageerror**（由公共夹具在用例收尾断言）——旧实现在这里必红，
 * 这正是本卡与「只是少个可选链」的区别：形状非法要走既定降级路径，而不是抛。
 *
 * ⚠️ 刻意**不**复用 `agent-ask-entry.spec.ts` 的「自选行入口」那条：它要先渲染
 * watchlist 首屏（150s 超时、对机器负载敏感），红灯来源会从 pageerror 漂到环境超时，
 * 判据就不干净了。
 */
test.describe("模型目录异常信封（#3939）", () => {
  test("目录回数组信封时：输入区照常可用且零 pageerror", async ({
    page,
    context,
    baseURL
  }) => {
    await injectSupabaseSession(context, baseURL!);
    await page.setViewportSize({ width: 1440, height: 900 });
    // 顺序敏感：后注册者优先 ⇒ 先铺全局兜底，再钉住目录端点
    await page.route(API_ROUTE, route =>
      route.fulfill({ json: { data: [], total: 0, message: "" } })
    );
    await page.route(/\/api\/agent\/models\/?(?:\?.*)?$/, route =>
      route.fulfill({ json: { data: [], total: 0, message: "" } })
    );

    await page.goto("/#/agent/chat");

    await expect(page.getByPlaceholder(/Enter 发送/)).toBeVisible();
    await expect(page.getByPlaceholder(/Enter 发送/)).toBeEditable();
    await expect(page.locator(".chat-model-btn")).toBeVisible();
    await expect(page.getByRole("button", { name: "发送" })).toBeVisible();

    // 页面不得停在断言前的冻结状态：能输入即说明 dock 没被异常打断
    await page.getByPlaceholder(/Enter 发送/).fill("目录坏了也要能提问");
    await expect(page.getByPlaceholder(/Enter 发送/)).toHaveValue(
      "目录坏了也要能提问"
    );
  });
});
