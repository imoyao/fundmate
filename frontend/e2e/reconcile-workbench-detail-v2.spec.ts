import { expect, test, type Page } from "./fixtures/test";

import type {
  DiscrepancyItem,
  DividendTaxPendingItem
} from "../src/api/reconciliation";
import { injectSupabaseSession } from "./support/session";

/**
 * 对账中心第二轮（用户视角细节）实机回归网。
 *
 * 钉的都是「读起来像不像给人用的」这类单测抓不到的事：
 *   ① 队列 12 条只渲染 10 条 + 分页器，翻页不重挂载、不写 URL；
 *   ② 点一条待办打开右侧抽屉，首屏能看见产品名 / 账本 / 差额 / 投资轨迹；
 *   ③ 差异表列名、补录弹窗标题与上下文：不许再出现
 *      「理论 / 实际 / 类型 / 孤儿 / 就地补充 / 设定持仓 / 裸 cash」。
 *   ④ 2026-11-19 场景化：三列数字叫「券商流水应剩 / 账本现记 / 差」，
 *      任务卡降级为 judge 段内的类型 chips（核对差异 / 补记缺漏 / 修正数据）。
 *
 * ⚠️ 桩注册顺序 = 后注册先匹配（与 reconcile-workbench-head.spec.ts 同一条坑）：
 * 最宽的 `/api/` 兜底必须最先注册，具体接口随后逐个覆盖。
 */

const LEDGER_NAME = "主账本";

/**
 * 返回类型直接标成后端契约 `DiscrepancyItem`，不另写一份 interface——
 * 契约加必填字段时本文件不改就类型报错，桩不会悄悄落后于真实出参。
 */
/** 12 条 > 每页 10 条；第 1 条是带产品名的 orphan（补录这笔），第 3 条是 special symbol */
const ROWS: DiscrepancyItem[] = Array.from({ length: 12 }, (_, i) => ({
  id: i + 1,
  domain: "B",
  ledger_id: 1,
  symbol: i === 2 ? "cash" : `60${String(i + 1).padStart(4, "0")}`,
  display_name: i === 0 ? "贵州茅台" : "",
  discrepancy_type: i === 0 ? "orphan" : "quantity",
  expected_value: 100,
  actual_value: 98,
  diff: -2,
  status: "pending",
  is_permanent: false,
  first_detected_at: "2026-11-01T08:00:00",
  updated_at: null
}));

const TXN_ROWS = [
  {
    id: 901,
    txn_type: "buy",
    trade_date: "2026-10-20",
    confirm_date: "2026-10-21",
    symbol: "600001",
    position_name: "贵州茅台",
    account_name: LEDGER_NAME,
    ledger_id: 1,
    position_id: 7,
    position_state: "held",
    quantity: 100,
    price: 170,
    amount: 17000,
    fee: 5
  },
  {
    id: 902,
    txn_type: "sell",
    trade_date: "2026-10-28",
    confirm_date: "2026-10-29",
    symbol: "600001",
    position_name: "贵州茅台",
    account_name: LEDGER_NAME,
    ledger_id: 1,
    position_id: 7,
    position_state: "held",
    quantity: 2,
    price: 175,
    amount: 350,
    fee: 1
  }
];

/** 域 E 的一条真待办：已卖出、账里没配上红利税（`待核对`） */
const TAX_ROW: DividendTaxPendingItem = {
  symbol: "SZ002311",
  name: "海大集团",
  account_name: LEDGER_NAME,
  year: 2026,
  status: "待核对",
  dividend_cents: 30000,
  dividend_on: "2026-09-16",
  tax_cents: 0,
  tax_on: null,
  ratio_pct: null
};

interface Call {
  method: string;
  path: string;
  body: unknown;
}

async function stubApis(page: Page): Promise<Call[]> {
  const calls: Call[] = [];
  page.on("pageerror", err => pageErrors.push(err.message));
  page.on("request", req => {
    const url = new URL(req.url());
    if (!url.pathname.startsWith("/api/")) return;
    let body: unknown = null;
    try {
      body = req.postDataJSON();
    } catch {
      body = req.postData();
    }
    calls.push({ method: req.method(), path: url.pathname, body });
  });

  // 兜底（最宽，最先注册）
  await page.route(
    url => url.pathname.startsWith("/api/"),
    route => route.fulfill({ json: { data: [], message: "" } })
  );

  await page.route(
    url => url.pathname.startsWith("/api/reconciliation/discrepancies"),
    route => route.fulfill({ json: { data: ROWS, message: "" } })
  );

  await page.route(
    url => url.pathname.startsWith("/api/e-account/reconciliation"),
    route =>
      route.fulfill({
        json: {
          data: {
            data_date: "2026-10-20",
            items: [],
            summary: {
              pending_count: 0,
              attributed_count: 0,
              ignored_count: 0,
              verified_count: 0
            }
          },
          message: ""
        }
      })
  );

  await page.route(
    url => url.pathname.startsWith("/api/reconciliation/ghost-duplicates"),
    route =>
      route.fulfill({
        json: { data: { groups: [], ignored_count: 0 }, message: "" }
      })
  );

  // 已忽略清单必须单独给数组：宽桩的 {groups:[], ignored_count:0} 被当成数组
  // 写进 ghostIgnored，会让 buildReconQueue 的 for...of 抛错、Vue 把 DOM 冻在加载态
  // （既不白屏也不报错，是最难查的一类假象）。窄桩后注册 ⇒ 优先级更高。
  await page.route(
    url =>
      url.pathname.startsWith("/api/reconciliation/ghost-duplicates/ignored"),
    route => route.fulfill({ json: { data: [], message: "" } })
  );

  await page.route(
    url => url.pathname.startsWith("/api/reconciliation/dividend-tax"),
    route => route.fulfill({ json: { data: [], message: "" } })
  );

  await page.route(
    url => url.pathname === "/api/ledgers/",
    route =>
      route.fulfill({
        json: { data: [{ id: 1, name: LEDGER_NAME }], message: "" }
      })
  );

  // 账本流水（比 /api/ledgers/ 更具体，后注册先匹配）
  await page.route(
    url => /\/api\/ledgers\/\d+\/transactions\/$/.test(url.pathname),
    route =>
      route.fulfill({
        json: {
          data: { items: TXN_ROWS, total: TXN_ROWS.length },
          message: ""
        }
      })
  );

  // 未按账本查时走的全局流水
  await page.route(
    url => url.pathname.startsWith("/api/transactions"),
    route =>
      route.fulfill({
        json: {
          data: TXN_ROWS,
          total: TXN_ROWS.length,
          page: 1,
          per_page: 50,
          message: ""
        }
      })
  );

  return calls;
}

async function openWorkbench(page: Page, query = ""): Promise<void> {
  await page.goto(`/#/investment/reconcile-workbench${query}`, {
    waitUntil: "commit"
  });
  await expect(page.locator(".workbench-head__title")).toBeVisible({
    timeout: 150_000
  });
  // 首屏 loader 全回来才渲染列表；冷启动（vite 现做依赖预构建）可能远慢于
  // 默认 15s，给足时间，别把「构建慢」误记成「页面没渲染」。
  await expect(page.locator(".recon-queue__item").first()).toBeVisible({
    timeout: 60_000
  });
}

let pageErrors: string[] = [];

test.describe("对账中心第二轮：抽屉 / 分页 / 用户语言", () => {
  test.setTimeout(240_000);

  test.beforeEach(async ({ context, baseURL }) => {
    await injectSupabaseSession(context, baseURL!);
    pageErrors = [];
  });

  // Vue 对渲染错误很「包容」：computed 抛错只留 warn，DOM 冻在末次成功渲染
  // （加载态），既没白屏也没崩。只断言「元素存在」会漏掉这类假象，故每条用例
  // 都额外钉一次「零未捕获异常」。
  test.afterEach(() => {
    expect(pageErrors).toEqual([]);
  });

  test("12 条待办只渲染 10 条，翻页不重挂载、不写 URL", async ({ page }) => {
    await stubApis(page);
    await openWorkbench(page);

    const items = page.locator(".recon-queue__item");
    await expect(items).toHaveCount(10);
    await expect(page.locator(".recon-pagination")).toBeVisible();
    // 12 条真实待办；导入交割单已移出队列，不再凑数
    await expect(page.locator(".recon-pagination")).toContainText("共 12 条");

    await page
      .locator(".workbench-head")
      .evaluate(el => el.setAttribute("data-mount-probe", "kept"));
    const firstTitle = await items
      .first()
      .locator(".recon-queue__title")
      .innerText();

    await page
      .locator(".recon-pagination .el-pager li", { hasText: "2" })
      .click();
    // 12 条真实待办 / 每页 10 条 ⇒ 第 2 页 2 条
    await expect(items).toHaveCount(2);
    const secondPageTitle = await items
      .first()
      .locator(".recon-queue__title")
      .innerText();
    expect(secondPageTitle).not.toBe(firstTitle);

    await expect(
      page.locator('.workbench-head[data-mount-probe="kept"]')
    ).toHaveCount(1);
    expect(new URL(page.url()).hash).not.toContain("domain=");
  });

  test("选中条目 / 筛选写地址栏：刷新后仍开着同一条，且不重挂载", async ({
    page
  }) => {
    await stubApis(page);
    await openWorkbench(page);

    // 挂载探针：写地址栏走 replaceState，页面不得重建（#2706）
    await page
      .locator(".workbench-head")
      .evaluate(el => el.setAttribute("data-mount-probe", "kept"));

    const items = page.locator(".recon-queue__item");
    const drawer = page.locator(".recon-detail-drawer");

    // ① 选中一条：地址栏带上 item，且页面没重建
    await page.locator(".recon-queue__title").first().click();
    await expect(drawer).toBeVisible();
    const pickedTitle = (
      await items.first().locator(".recon-queue__title").innerText()
    ).trim();
    await expect.poll(() => new URL(page.url()).hash).toContain("item=disc-1");
    await expect(
      page.locator('.workbench-head[data-mount-probe="kept"]')
    ).toHaveCount(1);

    // ② 再选另一条（抽屉还开着时点不到队列 → 先关，再选第二条）
    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();
    await expect.poll(() => new URL(page.url()).hash).not.toContain("item=");

    // ③ 刷新：存档状态里只有筛选（关键词），队列被筛到 1 条
    await page.locator(".recon-filter__search input").fill("600001");
    await expect
      .poll(() => new URL(page.url()).hash)
      .toContain("keyword=600001");
    await expect(
      page.locator('.workbench-head[data-mount-probe="kept"]')
    ).toHaveCount(1);

    // ④ 在筛过的队列里选中那唯一一条 → 刷新后同一条详情仍开着
    await page.locator(".recon-queue__title").first().click();
    await expect(drawer).toBeVisible();
    await expect.poll(() => new URL(page.url()).hash).toContain("item=disc-1");

    await page.reload({ waitUntil: "commit" });
    await expect(drawer).toBeVisible({ timeout: 150_000 });
    await expect(drawer.locator(".recon-detail__title")).toContainText(
      pickedTitle.slice(0, 2)
    );
    await expect(page.locator(".recon-filter__search input")).toHaveValue(
      "600001"
    );
    await expect(items).toHaveCount(1);
  });

  test("队列不露存储术语：产品名优先、cash 翻成现金、零「孤儿」", async ({
    page
  }) => {
    await stubApis(page);
    await openWorkbench(page);

    const queue = page.locator(".recon-queue");
    await expect(queue).toContainText("贵州茅台");
    await expect(queue).toContainText("现金");
    await expect(queue).toContainText("这不是一只产品");
    await expect(queue).not.toContainText("cash");
    await expect(queue).not.toContainText("孤儿");
    await expect(queue).toContainText("有持仓、缺流水");
  });

  test("点开待办：右侧抽屉给出产品、账本、差额与投资轨迹", async ({ page }) => {
    await stubApis(page);
    await openWorkbench(page);

    await expect(page.locator(".recon-detail-drawer")).toBeHidden();
    await page.locator(".recon-queue__title").first().click();

    const drawer = page.locator(".recon-detail-drawer");
    await expect(drawer).toBeVisible();
    await expect(drawer.locator(".recon-detail__title")).toContainText(
      "贵州茅台"
    );
    await expect(drawer.locator(".recon-detail__ledger")).toContainText(
      LEDGER_NAME
    );
    await expect(drawer.locator(".recon-context")).toContainText(
      "券商流水应剩"
    );
    await expect(drawer.locator(".recon-context")).toContainText("账本现记");

    const trail = drawer.locator(".recon-trail");
    await expect(trail).toContainText("这个产品的投资轨迹");
    // 账本名只在头部出现一次；轨迹提示只报笔数
    await expect(trail.locator(".recon-trail__hint")).not.toContainText(
      LEDGER_NAME
    );
    // 文案口径：从「最近 N 笔交易」改为「共 N 笔，已显示 M 笔」
    await expect(trail.locator(".recon-trail__hint")).toContainText(
      "共 2 笔，已显示 2 笔"
    );
    await expect(trail.locator(".recon-trail__tip")).toContainText(
      "流水记错了可以直接编辑或删除"
    );
  });

  test("差异表说人话，补录弹窗带上下文且不再叫「设定持仓」", async ({
    page
  }) => {
    await stubApis(page);
    await openWorkbench(page, "?domain=B");

    const drawer = page.locator(".recon-detail-drawer");
    await expect(drawer).toBeVisible();

    const header = drawer.locator(".disc-table .el-table__header");
    for (const label of ["产品", "问题", "券商流水应剩", "账本现记", "差"]) {
      await expect(header).toContainText(label);
    }
    await expect(header).not.toContainText("理论");
    await expect(header).not.toContainText("类型");

    await drawer
      .locator(".disc-table tbody tr")
      .first()
      .getByRole("button", { name: "补录这笔" })
      .click();

    const dialog = page.locator(".el-dialog");
    await expect(dialog.locator(".el-dialog__title")).toContainText(
      "补录这笔 · 贵州茅台"
    );
    await expect(dialog.locator(".recon-supplement-context")).toContainText(
      LEDGER_NAME
    );
    await expect(dialog.locator(".recon-supplement-context")).toContainText(
      "券商流水应剩"
    );
    await expect(dialog).toContainText("把持仓改成");
    await expect(dialog).not.toContainText("设定持仓");
    await expect(dialog).not.toContainText("就地补充");
    await expect(dialog).not.toContainText("请填写");
  });

  test("「把持仓改成」是覆盖式 SET：先二次确认，载荷不带 op_type", async ({
    page
  }) => {
    const calls = await stubApis(page);
    await openWorkbench(page, "?domain=B");

    const drawer = page.locator(".recon-detail-drawer");
    await expect(drawer).toBeVisible();
    await drawer
      .locator(".disc-table tbody tr")
      .first()
      .getByRole("button", { name: "补录这笔" })
      .click();

    const dialog = page.locator(".el-dialog.recon-supplement");
    await dialog.getByRole("tab", { name: "把持仓改成" }).click();
    await expect(dialog).toContainText("改完不会新增买卖记录");

    // set 分支只有 份额 / 成本 两个数字框：手续费只出现在 increment 分支
    // （存入/取出无成交费，set 是覆盖式锚点不记流水），故 nth 序号不会错位。
    // 若日后 set 分支也加字段，这里必须改成按 label 定位，别再数序号。
    const numbers = dialog.locator(".el-input-number input");
    await numbers.nth(0).fill("120");
    await numbers.nth(0).press("Tab");
    await numbers.nth(1).fill("1.2345");
    await numbers.nth(1).press("Tab");

    const posted = () =>
      calls.filter(
        c =>
          c.method === "POST" &&
          c.path.startsWith("/api/reconciliation/adjustments")
      );

    await dialog.getByRole("button", { name: "改成这个持仓" }).click();
    const confirmBox = page.locator(".el-message-box");
    await expect(confirmBox).toContainText("确认改成这个持仓");
    await expect(confirmBox).toContainText("120 份");
    await confirmBox.getByRole("button", { name: "再看看" }).click();
    expect(posted()).toHaveLength(0);

    await dialog.getByRole("button", { name: "改成这个持仓" }).click();
    await page
      .locator(".el-message-box")
      .getByRole("button", { name: "确认修改" })
      .click();
    await expect.poll(() => posted().length).toBe(1);

    const payload = posted()[0].body as Record<string, unknown>;
    expect(payload).toMatchObject({
      kind: "set",
      symbol: "600001",
      name: "贵州茅台",
      ledger_id: 1,
      quantity: 120,
      avg_price: 1.2345
    });
    // set 走 upsert_from_holding（覆盖锚点），不是补一笔流水
    expect(payload).not.toHaveProperty("op_type");
    expect(payload).not.toHaveProperty("confirm_date");
    expect(payload).toHaveProperty("snapshot_date");
  });

  test("点开待办：处理动作只给这一条一个按钮，不再把整张域表重列一遍", async ({
    page
  }) => {
    await stubApis(page);
    await openWorkbench(page);

    await page.locator(".recon-queue__title").first().click();

    const drawer = page.locator(".recon-detail-drawer");
    await expect(drawer).toBeVisible();

    // 选中具体一条：处理动作区给出聚焦单条动作的组件
    await expect(drawer.locator(".recon-item-action")).toBeVisible();
    await expect(drawer.locator(".recon-item-action")).toContainText(
      "补录这笔"
    );

    // 不应再把整张差异表（域面板）重列一遍——那和外面队列重复
    await expect(drawer.locator(".disc-table")).toHaveCount(0);
  });

  test("点「补记这笔税」：弹窗必须挂到 body，不许被抽屉的淡化层压成半透明", async ({
    page
  }) => {
    await stubApis(page);
    // 域 E 造一条真待办。后注册 ⇒ 覆盖 stubApis 里的空桩（同本文件「后注册先匹配」约定）
    await page.route(
      url => url.pathname.startsWith("/api/reconciliation/dividend-tax"),
      route =>
        route.fulfill({
          json: {
            data: {
              items: [TAX_ROW],
              count: 1,
              pending_count: 1,
              total_cents: TAX_ROW.dividend_cents,
              deferred_count: 0,
              deferred_dividend_cents: 0,
              exempt_count: 0,
              exempt_dividend_cents: 0
            },
            message: ""
          }
        })
    );
    await openWorkbench(page);

    // 队列第 1 页只列 10 条，红利税那条在「补记缺漏」里：先按任务筛掉别的
    await page.locator(".recon-task-chip", { hasText: "补记缺漏" }).click();
    await page
      .locator(".recon-queue__item", { hasText: "海大集团" })
      .locator(".recon-queue__title")
      .click();
    const drawer = page.locator(".recon-detail-drawer");
    await expect(drawer).toBeVisible();

    await drawer.getByRole("button", { name: "补记这笔税" }).click();
    const dialog = page
      .locator(".el-dialog")
      .filter({ hasText: "补记这笔分红的扣税" });
    await expect(dialog).toBeVisible();

    // 判据一（结构）：弹窗必须 teleport 到 body。留在抽屉里时它是
    // `.recon-detail__body` 的后代，而 `AppDrawer` 在二级弹窗打开时
    // 会给 header / body / footer 挂 `.is-dimmed`（opacity .3）。
    expect(
      await dialog.evaluate(el => el.closest(".recon-detail__body") === null)
    ).toBe(true);

    // 判据二（症状，真机采样 2026-12-02 用户截图）：弹窗与自身遮罩的有效不透明度
    // 必须为 1。opacity 不可继承，只能沿祖先链相乘——0.3 就是「弹窗半透明、
    // 底下队列与抽屉文字直接透上来」的那张图。等动画收尾再取，避免读在 fade 中。
    await expect
      .poll(
        () =>
          dialog.evaluate(el => {
            let node: HTMLElement | null = el as HTMLElement;
            let acc = 1;
            while (node) {
              acc *= Number(window.getComputedStyle(node).opacity);
              node = node.parentElement;
            }
            return acc;
          }),
        { timeout: 5_000 }
      )
      .toBe(1);
  });

  test("judge 段类型 chips：核对差异带件数，点击只筛这一类", async ({
    page
  }) => {
    await stubApis(page);
    await openWorkbench(page);

    // judge 段内出现三类财务动作 chips（核对差异 / 补记缺漏 / 修正数据）
    const chips = page.locator(".recon-task-chip");
    await expect(chips).toHaveCount(3);

    // 12 条差异全是「核对差异」，件数挂在 chip 上
    await expect(
      chips.filter({ hasText: "核对差异" }).locator(".recon-task-chip__count")
    ).toHaveText("12");
    // 补记缺漏 / 修正数据本桩里没有待判断项，不挂 0 角标
    await expect(
      chips.filter({ hasText: "补记缺漏" }).locator(".recon-task-chip__count")
    ).toHaveCount(0);

    // 点击「核对差异」只筛 verify：本桩 12 条都是 verify，件数不变
    await chips.filter({ hasText: "核对差异" }).click();
    await expect(page.locator(".recon-task-chip.is-active")).toContainText(
      "核对差异"
    );
    await expect(page.locator(".recon-pagination")).toContainText("共 12 条");
  });
});
