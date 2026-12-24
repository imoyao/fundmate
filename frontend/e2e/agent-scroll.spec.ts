import { API_ROUTE } from "./support/api-route";
import { expect, test, type Page } from "./fixtures/test";
import { injectSupabaseSession } from "./support/session";

/**
 * 对话页的「单滚动 + 贴底输入区」契约（2026-11 反馈「下拉滚动条太多」的回归网）。
 *
 * 背景：上一版把页面高度钉死、让 `.chat-list` 自己滚，于是外层 el-scrollbar
 * （页脚 / 对账横幅都在它的内容流里）多出一条滚动条，页面上同时出现三条。
 * 现在回到 design.md 的单一滚动：页面自己滚，输入区 sticky 贴底。
 *
 * 判据只认机器可验的四条，避免「看着像」：
 * 1. 消息列**不是**滚动容器（overflow-y 为 visible）；
 * 2. 长会话滚到顶时，dock 的底边仍等于视口底（sticky 生效，没被顶到折线以下）；
 * 3. **输入胶囊的位置不随内容量变化**（2026-11-26 反馈「输入框随时漂移」：
 *    `.chat-list` 少一个 flex-grow 就会让 dock 紧跟内容、下方留白，实测空态 781px、
 *    发一条后 433px，上移 348px）；
 * 4. **对账横幅出现时外层不多出滚动条**，且贴底输入区不位移（横幅在 el-scrollbar
 *    的内容流里、不在视口高预算内；页面按 lay-content 实测的 `--app-banner-height`
 *    减掉它。漏减实测溢出 56px、外层立刻多一条滚动条）。
 */

const items = Array.from({ length: 7 }, (_, i) => ({
  session_id: `sess-scroll-${i}`,
  title: `滚动契约会话 ${i + 1}`,
  goal: "分析账户收益",
  preview: `滚动契约会话 ${i + 1}`,
  turn_count: 1,
  created_at: "2026-11-20T10:00:00+08:00",
  updated_at: "2026-11-20T10:05:00+08:00"
}));

const LONG_TURNS = 12;

/**
 * 除会话列表外的接口一律 404 ⇒ 对账横幅不会出现。
 *
 * 为什么每个几何用例都要调：横幅是**异步**出现的（getMe + 差异列表），
 * 而它一旦出现就会让页面少 59px。断「胶囊位置」的用例若碰上它在中途出现，
 * 会量到 55px 的假漂移（本轮实测：同一份代码，有后端数据时红、无数据时绿）。
 * 后注册的桩优先匹配，所以本函数必须在各用例的具体桩**之前**调用。
 */
async function mockNoBanner(page: Page): Promise<void> {
  await page.route(API_ROUTE, route =>
    route.fulfill({ status: 404, json: { data: null, message: "e2e 未打桩" } })
  );
}

/**
 * 等字体与布局结算完再量像素。
 *
 * 首屏 webfont 落地会让 hero 高度变化 2~3px（实测 page 719 → 716），
 * 而胶囊位置是像素级断言；不等这一下，容差 1px 会时红时绿。
 * 这不是「等接口」，是等渲染本身稳定——横幅的显隐由 mockNoBanner 钉死。
 */
async function settle(page: Page): Promise<void> {
  await page.evaluate(async () => {
    await document.fonts.ready;
  });
  await page.waitForTimeout(250);
}

/**
 * 展开左栏（2026-12-19 起 <2xl 默认收起，见 `useAgentRail`）。
 *
 * 本文件的几何契约大多以「左栏展开」为基线：会话条目在左栏里、1440 下对话列
 * 上限 880 也只在展开态成立（收起态换 `--solo` 档，上限 1200）。
 * 显式点开而不是靠默认值：默认形态是随视口变的，把它写进用例只会让断言
 * 依赖「测试跑在哪个分辨率」。
 */
async function openRail(page: Page): Promise<void> {
  const rail = page.locator(".agent-rail");
  if ((await rail.count()) === 0) {
    await page.getByRole("button", { name: "会话记录", exact: true }).click();
  }
  await expect(rail).toBeVisible();
}

test("空态：消息列不自成滚动容器（只有外层一条）", async ({
  page,
  context,
  baseURL
}) => {
  await injectSupabaseSession(context, baseURL!);
  await mockNoBanner(page);
  await page.route(/\/api\/agent\/sessions\/?(?:\?.*)?$/, route =>
    route.fulfill({
      json: { data: items, total: items.length, page: 1, per_page: 50 }
    })
  );

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/agent/chat");
  await openRail(page);
  await expect(page.getByText("7 条")).toBeVisible();

  const overflowY = await page.evaluate(
    () =>
      getComputedStyle(document.querySelector(".chat-list") as HTMLElement)
        .overflowY
  );
  expect(overflowY).toBe("visible");
});

test("长会话：滚到顶后 dock 仍贴视口底", async ({ page, context, baseURL }) => {
  await injectSupabaseSession(context, baseURL!);
  await mockNoBanner(page);
  await page.route(
    /\/api\/agent\/sessions\/sess-scroll-0\/?(?:\?.*)?$/,
    route =>
      route.fulfill({
        json: {
          data: {
            session_id: "sess-scroll-0",
            title: "滚动契约会话 1",
            goal: "分析账户收益",
            turn_count: LONG_TURNS,
            created_at: "2026-11-20T10:00:00+08:00",
            updated_at: "2026-11-20T10:05:00+08:00",
            messages: Array.from({ length: LONG_TURNS }, (_, i) => ({
              user: `第 ${i + 1} 问：我的持仓现在值多少钱？`,
              assistant: `第 ${i + 1} 轮回答：持仓成本 15200.00 元，当前浮亏 8.4%。补两句让内容够长，确保页面产生纵向滚动。`
            }))
          }
        }
      })
  );
  await page.route(/\/api\/agent\/sessions\/?(?:\?.*)?$/, route =>
    route.fulfill({
      json: { data: items, total: items.length, page: 1, per_page: 50 }
    })
  );

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/agent/chat");
  await openRail(page);
  await expect(page.getByText("7 条")).toBeVisible();
  await page.locator(".session-history__item").first().click();
  await expect(
    page.getByText(`第 ${LONG_TURNS} 轮回答`, { exact: false })
  ).toBeVisible();

  // 滚到顶：dock 若没 sticky，会被内容顶到视口之外
  await page.evaluate(() => {
    const wrap = document.querySelector(
      ".app-main .el-scrollbar__wrap"
    ) as HTMLElement;
    wrap.scrollTop = 0;
  });
  await page.waitForTimeout(300);

  const box = await page.evaluate(() => {
    const dock = document.querySelector(".chat-dock") as HTMLElement;
    const r = dock.getBoundingClientRect();
    const wrap = document.querySelector(
      ".app-main .el-scrollbar__wrap"
    ) as HTMLElement;
    return {
      dockBottom: Math.round(r.bottom),
      dockTop: Math.round(r.top),
      viewportBottom: window.innerHeight,
      pageScrolls: wrap.scrollHeight > wrap.clientHeight
    };
  });

  // 页面确实需要滚动（否则这条用例证明不了 sticky）
  expect(box.pageScrolls).toBe(true);
  // dock 完整落在视口内，且底边贴住视口底（±1px 容差给亚像素）
  expect(Math.abs(box.dockBottom - box.viewportBottom)).toBeLessThanOrEqual(1);
  expect(box.dockTop).toBeLessThan(box.viewportBottom);
});

test("输入框不随内容量漂移：空态与单轮会话的胶囊位置相同", async ({
  page,
  context,
  baseURL
}) => {
  await injectSupabaseSession(context, baseURL!);
  await mockNoBanner(page);

  // 一轮的短会话：内容远不足一屏——正是「dock 紧跟内容、下方留白」的复现条件
  await page.route(
    /\/api\/agent\/sessions\/sess-scroll-1\/?(?:\?.*)?$/,
    route =>
      route.fulfill({
        json: {
          data: {
            session_id: "sess-scroll-1",
            title: "滚动契约会话 2",
            goal: "分析账户收益",
            turn_count: 1,
            created_at: "2026-11-20T10:00:00+08:00",
            updated_at: "2026-11-20T10:05:00+08:00",
            messages: [{ user: "问一句", assistant: "答一句" }]
          }
        }
      })
  );
  await page.route(/\/api\/agent\/sessions\/?(?:\?.*)?$/, route =>
    route.fulfill({
      json: { data: items, total: items.length, page: 1, per_page: 50 }
    })
  );

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/agent/chat");
  await openRail(page);
  await expect(page.getByText("7 条")).toBeVisible();
  await expect(page.locator(".recon-banner")).toHaveCount(0);
  await settle(page);

  // 量「胶囊」而不是 dock 容器：状态行出现时 dock 会向上长，但胶囊不该动
  const pillTop = () =>
    page
      .locator(".chat-input-pill")
      .evaluate(el => Math.round(el.getBoundingClientRect().top));

  const emptyTop = await pillTop();
  await page.locator(".session-history__item").nth(1).click();
  await expect(page.getByText("答一句")).toBeVisible();
  const shortTop = await pillTop();

  expect(Math.abs(shortTop - emptyTop)).toBeLessThanOrEqual(1);
});

/**
 * 对账横幅 ↔ 页面高度预算（2026-11 反馈的遗留项）。
 *
 * 横幅挂在布局层、在 el-scrollbar 的内容流里；对话页按视口算 min-height 时必须把它
 * 一起减掉，否则总量比可用高度多出横幅那一截 ⇒ 外层多一条滚动条、贴底输入区被顶出折线。
 *
 * 用「同一页面 A/B」而不是两个独立用例：基线必须先证明**没有**横幅，
 * 否则「有横幅时也没溢出」可能只是因为桩没生效（恒真空断言）。
 */
test("对账横幅出现时：外层不多出滚动条，贴底输入区不位移", async ({
  page,
  context,
  baseURL
}) => {
  await injectSupabaseSession(context, baseURL!);

  const pad = (n: number) => String(n).padStart(2, "0");
  const d = new Date();
  d.setDate(d.getDate() - 30);
  const staleAt = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T06:06:39`;

  // 兜底先注册（后注册的优先匹配）：除会话列表外一律 404 ⇒ 首屏不该有横幅
  await page.route(API_ROUTE, route =>
    route.fulfill({ status: 404, json: { data: null, message: "e2e 未打桩" } })
  );
  await page.route(/\/api\/agent\/sessions\/?(?:\?.*)?$/, route =>
    route.fulfill({
      json: { data: items, total: items.length, page: 1, per_page: 50 }
    })
  );

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/agent/chat");
  await openRail(page);
  await expect(page.getByText("7 条")).toBeVisible();
  await expect(page.locator(".recon-banner")).toHaveCount(0);
  await settle(page);

  const measure = () =>
    page.evaluate(() => {
      const el = (s: string) => document.querySelector(s) as HTMLElement | null;
      const wrap = el(".app-main .el-scrollbar__wrap");
      const banner = el(".recon-banner");
      const pill = el(".chat-input-pill");
      return {
        bannerH: banner?.offsetHeight ?? 0,
        // 外层还有没有第二条滚动条：这是本用例要钉死的量
        overflow: wrap ? wrap.scrollHeight - wrap.clientHeight : -1,
        pillBottom: pill ? Math.round(pill.getBoundingClientRect().bottom) : -1,
        viewportBottom: window.innerHeight
      };
    });

  const baseline = await measure();
  expect(baseline.bannerH).toBe(0);
  expect(baseline.overflow).toBeLessThanOrEqual(1);

  // 挂上三类问题的桩并重载（重载后横幅才重新取数）
  await page.route(/\/api\/reconciliation\/discrepancies/, route =>
    route.fulfill({
      json: {
        data: [
          {
            id: 1,
            domain: "B",
            symbol: "600519",
            discrepancy_type: "quantity",
            status: "pending",
            diff: 1000,
            first_detected_at: staleAt
          }
        ],
        message: ""
      }
    })
  );
  await page.route(/\/api\/reconciliation\/dangling-refs\/$/, route =>
    route.fulfill({
      json: {
        data: {
          total: 3,
          fixable_count: 2,
          group_count: 1,
          batch_count: 1,
          null_symbol: 1,
          null_trade_date: 2,
          groups: [],
          batches: []
        },
        message: ""
      }
    })
  );
  await page.route(/\/api\/reconciliation\/orphan-ledger\/$/, route =>
    route.fulfill({
      json: {
        data: {
          total: 2,
          fixable_count: 1,
          blocked_count: 1,
          batch_count: 1,
          groups: [],
          batches: []
        },
        message: ""
      }
    })
  );

  await page.reload();
  await expect(page.locator(".recon-banner")).toBeVisible({ timeout: 60_000 });
  await settle(page); // 等 ResizeObserver 量完、页面高度回写后再量

  const withBanner = await measure();
  // 先证桩真的生效：横幅在场且占了高度
  expect(withBanner.bannerH).toBeGreaterThan(0);
  // ① 外层不多出滚动条（容差 1px 给亚像素）
  expect(withBanner.overflow).toBeLessThanOrEqual(1);
  // ② 贴底输入区不位移：横幅只挤压页面顶部，不会把输入框推下折线
  expect(
    Math.abs(withBanner.pillBottom - baseline.pillBottom)
  ).toBeLessThanOrEqual(1);
  expect(withBanner.pillBottom).toBeLessThanOrEqual(withBanner.viewportBottom);
});

/**
 * 2026-12 UI 复核：三处比例契约。
 *
 * 动因（同一张截图暴露的四个问题，前三条由本用例钉住）：
 * 1. 页头横跨「左栏 + 对话列」，宽屏时标题在左、对话居中到右，两条竖线错开最多 300px；
 * 2. 对话列固定 760px，1920 宽下左栏与对话列之间空 350px；
 * 3. 输入区三件套高度不一（档位 24 / 胶囊 41 / 按钮 44），底边对齐而顶边参差。
 *
 * 2026-12-09 二次复核（D168）：第 3 条已不是「调高度」能解决的——档位控件当时摆在
 * 胶囊**外面**（88×44 r6 的下拉盒 + 44 胶囊 + 44 正圆按钮），一行三种形状、三种圆角、
 * 两套焦点环。改成「一个胶囊装下三件」之后，本条判据随之改写：
 * **开关与发送都在胶囊内部**（右缘不越界、左缘在胶囊内），且二者与胶囊内容区同高 32。
 * 判据仍只量几何，不看截图：标题 / 对话列左边缘相差 ≤1px；1440 视口下对话列 = 880px；
 * 空态即单行胶囊 44px，且**第一行文字与工具条共一条水平中线**（2026-12-22 起：默认
 * 行数回到 1）；有对话时消息块贴到输入区上方（justify-content: flex-end）。模型选择器
 * 贴发送按钮在右侧，不再与能力/开关堆在左边。
 */
test("页头与对话列同轴、列宽 880、输入区单胶囊（2026-12 比例复核）", async ({
  page,
  context,
  baseURL
}) => {
  await injectSupabaseSession(context, baseURL!);
  await mockNoBanner(page);
  await page.route(/\/api\/agent\/chat\/stream\/?$/, route =>
    route.fulfill({ status: 501, json: { data: null, message: "no stream" } })
  );
  await page.route(/\/api\/agent\/chat\/?$/, route =>
    route.fulfill({
      status: 503,
      json: {
        data: null,
        message: "AI 服务额度已用尽（上游模型限额）",
        error_code: 5001
      }
    })
  );

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/agent/chat");
  await expect(page.getByPlaceholder(/Enter 发送/)).toBeVisible();
  // 列宽 880 是「左栏展开」档的上限；<2xl 默认收起会切到 --solo 档（1200），
  // 故先显式展开，量到的才是本条要钉的那一档
  await openRail(page);
  await settle(page);

  const box = await page.evaluate(() => {
    const rect = (s: string) => {
      const el = document.querySelector(s) as HTMLElement;
      const r = el.getBoundingClientRect();
      return {
        left: Math.round(r.left),
        right: Math.round(r.right),
        top: Math.round(r.top),
        bottom: Math.round(r.bottom),
        height: Math.round(r.height)
      };
    };
    return {
      title: rect(".page-header__title"),
      column: rect(".chat-column"),
      dock: rect(".chat-dock__inner"),
      thinking: rect(".chat-thinking"),
      pill: rect(".chat-input-pill"),
      field: rect(".chat-input-field textarea"),
      model: rect(".chat-model-btn"),
      send: rect(".chat-send"),
      // 第一行文字的垂直中线：量「字」而不是 textarea 框——旧实现的错位正出在
      // 「框和按钮底边对齐、字却被吊在框的上半部」，只量框会整条判据假绿。
      textCenter: (() => {
        const ta = document.querySelector(
          ".chat-input-pill textarea"
        ) as HTMLElement;
        const cs = getComputedStyle(ta);
        const pad = parseFloat(cs.paddingTop) || 0;
        const lh = parseFloat(cs.lineHeight) || 20;
        return Math.round(ta.getBoundingClientRect().top + pad + lh / 2);
      })()
    };
  });

  // 页头与对话列同一条左边缘（±1px 给亚像素）
  expect(Math.abs(box.title.left - box.column.left)).toBeLessThanOrEqual(1);
  // 1440 视口（左栏 232 在侧）下对话列吃满 880px 上限，dock 与它同宽
  expect(box.column.right - box.column.left).toBe(880);
  expect(box.dock.left).toBe(box.column.left);
  expect(box.dock.right).toBe(box.column.right);

  // 空态即**单行**胶囊（2026-12-22 用户反馈「空态是个两行空框、第一行字偏上」）：
  // 胶囊恒为 44px（1 边框 + 5 padding + 32 内容 + 5 padding + 1 边框），
  // textarea 单行落在内容区里（≥28px；不写死具体行高，换字体不该误红）。
  expect(box.pill.height).toBe(44);
  expect(box.field.height).toBeGreaterThanOrEqual(28);
  expect(box.thinking.height).toBe(32);
  expect(box.send.height).toBe(32);
  expect(box.thinking.left).toBeGreaterThan(box.pill.left);
  expect(box.send.right).toBeLessThan(box.pill.right);
  // 本卡的核心契约：**第一行文字与工具条共一条水平中线**（2026-12-22）。
  // 旧实现实测偏 19px——textarea 两行 + `align-items: flex-end` 让按钮贴底、
  // 字被吊在框的上半部，就是用户截图里「输入框很奇怪」的来源。容差 2px：
  // 文字盒（行高 21）与按钮盒（32）的居中差异不参与判定。
  expect(
    Math.abs(box.textCenter - (box.thinking.top + box.thinking.bottom) / 2)
  ).toBeLessThanOrEqual(2);
  // 三件在同一行同一条底边（±1px 给亚像素）——上一版的「顶边参差」就是这个判据缺位
  expect(Math.abs(box.thinking.bottom - box.send.bottom)).toBeLessThanOrEqual(
    1
  );
  expect(box.thinking.bottom).toBeLessThanOrEqual(box.pill.bottom);
  // 开关在左、发送在右（顺序被样式或 DOM 改动打乱时这里先红）
  expect(box.thinking.right).toBeLessThan(box.send.left);
  // 模型选择器贴发送按钮在右侧（2026-12-20「别都堆在左边」）：
  // 模型在开关右侧、发送左侧，二者水平相邻（中间只隔 6px gap）。
  expect(box.model.left).toBeGreaterThan(box.thinking.right);
  expect(box.model.right).toBeLessThanOrEqual(box.send.left);
  expect(box.send.left - box.model.right).toBeLessThanOrEqual(10);

  // 有对话时消息贴底（不再悬在页面上半部、与输入框隔一整屏空白）
  await page.getByPlaceholder(/Enter 发送/).fill("现在市场温度是多少?");
  await page.getByRole("button", { name: "发送" }).click();
  await expect(page.locator(".msg--error")).toBeVisible();
  const justify = await page.evaluate(
    () =>
      getComputedStyle(document.querySelector(".chat-list") as HTMLElement)
        .justifyContent
  );
  // ⚠️ Chromium 158+ 把 `justify-content: flex-end` 序列化成 "flow-end"（本机 Edge 158
  //    实测：`getComputedStyle` 返回 "flow-end"，裸 flex-end 会假红）。两者是同一个值，
  //    按集合判定；若有人改成 flex-start / center，这里仍然会红。
  expect(["flex-end", "flow-end"]).toContain(justify);
});

/**
 * 输入区悬停的「一个形状只画一次」（2026-12 用户反馈「框线难看」的回归网）。
 *
 * 缺陷形态：输入基线给 el-textarea 的 hover 反馈是「1px 品牌色内描边」
 * （`element-plus.scss` 的 `--input-hover-border-color` → `--brand-500`）。
 * 那一圈在 40px 高的表单框里是对的，但套进 880px 宽的输入胶囊后，它被画成
 * **只包住文字区的直角矩形**（实测 `rgb(246,153,136) 0 0 0 1px inset`），
 * 与圆角胶囊打架——截图上就是一条从开关右侧拉到发送按钮左侧的红线。
 *
 * 判据不看截图、不比对具体色值（色值随主题变），只断两条语义：
 * 1. 内层 textarea 在 hover 前后**完全一致**，且始终没画出可见的圈；
 * 2. 胶囊自己的边框在 hover 时确实变了（反馈没被一起删掉）。
 */
test("输入区悬停只在胶囊边框上表达：内层 textarea 不得再描一圈", async ({
  page,
  context,
  baseURL
}) => {
  await injectSupabaseSession(context, baseURL!);
  await mockNoBanner(page);
  await page.route(/\/api\/agent\/chat\/stream\/?$/, route =>
    route.fulfill({ status: 501, json: { data: null, message: "no stream" } })
  );

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/agent/chat");
  await expect(page.getByPlaceholder(/Enter 发送/)).toBeVisible();
  await settle(page);

  /** 抽 box-shadow 里所有颜色的 alpha：有一个不透明就说明真画了一圈 */
  const paintsRing = (shadow: string) =>
    [...shadow.matchAll(/rgba?\(([^)]+)\)/g)].some(m => {
      const parts = m[1].split(",").map(s => s.trim());
      return parts.length < 4 || Number(parts[3]) > 0;
    });

  const read = () =>
    page.evaluate(() => {
      const ta = document.querySelector(
        ".chat-input-pill textarea"
      ) as HTMLElement;
      const pill = document.querySelector(".chat-input-pill") as HTMLElement;
      return {
        taShadow: getComputedStyle(ta).boxShadow,
        pillBorder: getComputedStyle(pill).borderColor
      };
    });

  // 先把鼠标移出输入区，取静止态基线
  await page.mouse.move(5, 5);
  await settle(page);
  const idle = await read();
  expect(paintsRing(idle.taShadow)).toBe(false);

  await page.locator(".chat-input-pill textarea").hover();
  await settle(page);
  const hovered = await read();

  // ① 内层不得因 hover 变出描边（回归时这里会从 rgba(0,0,0,0) 变成品牌色）
  expect(hovered.taShadow).toBe(idle.taShadow);
  expect(paintsRing(hovered.taShadow)).toBe(false);
  // ② 反馈仍要在：胶囊自己的边框变了
  expect(hovered.pillBorder).not.toBe(idle.pillBorder);
});

/**
 * 2026-12-18 用户反馈「输入的问题量大时输入框畸变」：旧实现一行 flex + 贴底，
 * textarea 长高后开关/发送吊在胶囊底边、滚动条带箭头、文字被挤成窄列。
 * 判据只量几何：多行时切成两行卡片（文本独占第一行、工具条第二行），
 * 圆角从 pill 降为 md；清空后又回到默认两行胶囊（2026-12-20 起默认两行）。
 */
test("多行输入切成两行卡片，不再挤成畸形胶囊", async ({
  page,
  context,
  baseURL
}) => {
  await injectSupabaseSession(context, baseURL!);
  await mockNoBanner(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/agent/chat");
  await expect(page.getByPlaceholder(/Enter 发送/)).toBeVisible();
  await settle(page);

  const ta = page.locator(".chat-input-pill textarea");
  await ta.fill(
    [
      "为什么涨的时候总怕利润回吐",
      "跌的时候又总想早点回本",
      "如果要设置一套纪律应该怎么设置",
      "请按账户里的真实数据回答"
    ].join("\n")
  );
  const pill = page.locator(".chat-input-pill");
  await expect(pill).toHaveClass(/chat-input-pill--multiline/);

  const multi = await page.evaluate(() => {
    const box = (s: string) => {
      const r = document.querySelector(s)!.getBoundingClientRect();
      return { top: r.top, bottom: r.bottom, left: r.left, right: r.right };
    };
    const pillEl = document.querySelector(".chat-input-pill") as HTMLElement;
    return {
      field: box(".chat-input-pill textarea"),
      cap: box(".chat-cap-btn"),
      send: box(".chat-send"),
      radius: parseFloat(getComputedStyle(pillEl).borderTopLeftRadius)
    };
  });

  // 工具条整行落在文本区下方，而不是吊在胶囊底边/和文字挤在同一行
  expect(multi.cap.top).toBeGreaterThan(multi.field.bottom - 2);
  expect(multi.send.top).toBeGreaterThan(multi.field.bottom - 2);
  expect(Math.abs(multi.cap.top - multi.send.top)).toBeLessThanOrEqual(2);
  // 圆角降为 md（12px），不再是 pill（9999px 会被夹到半高）
  expect(multi.radius).toBeLessThanOrEqual(16);

  await ta.fill("");
  await expect(pill).not.toHaveClass(/chat-input-pill--multiline/);
  const single = await page.evaluate(() => {
    const pillEl = document.querySelector(".chat-input-pill")!;
    const fieldEl = document.querySelector(
      ".chat-input-pill textarea"
    ) as HTMLElement;
    return {
      pill: Math.round(pillEl.getBoundingClientRect().height),
      field: Math.round(fieldEl.getBoundingClientRect().height)
    };
  });
  // 清空后回到**空态单行**胶囊（2026-12-22 起默认一行）：胶囊 44px、textarea ≥28px。
  // 不再断「胶囊 − textarea = 12」——min-height 44 撑住后单行 textarea 与胶囊的高差
  // 是 13（44 − 31），把它写死等于把字体行高钉进用例。
  expect(single.pill).toBe(44);
  expect(single.field).toBeGreaterThanOrEqual(28);
});
