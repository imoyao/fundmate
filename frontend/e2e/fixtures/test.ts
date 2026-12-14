import { expect, test as base } from "@playwright/test";
import type { BrowserContext, Locator, Page, Route } from "@playwright/test";

// spec 把 `type Page` 等和 test 写在同一条 import 里（全仓 30+ 处），
// 夹具必须原样 re-export，批量切导入时才不会出现 TS2305。
export { expect };
export type { BrowserContext, Locator, Page, Route };

/**
 * 全站 e2e 的公共 `test`：在原生 Playwright test 上挂一个 **auto fixture**，
 * 每个用例自动收集 `pageerror` 并在收尾时断言为空。
 *
 * ## 为什么要收口到公共夹具（2026-12-07，源 #3467）
 *
 * 策略诊断卡曾整卡停渲染：后端返回 164 条，前端模板里 `value.toFixed()` 抛错，
 * Vue 只 warn、DOM 冻结在筛选栏，内容断言若也停在那一步就会「恰好通过」。
 * 当时只有那一个 spec 挂了 pageerror 监听，其余用例对同类缺陷全无感知。
 *
 * 但更强的问题是「写进规范没人执行」：全仓 86 个 spec 里已有十几处各写各的
 * `page.on("pageerror", ...)`，写法/断言强度不一，新用例仍可能裸导入
 * `@playwright/test` 而完全绕过。所以：
 *   - 夹具用 `auto: true`，用例**不需要记得请求**它就生效；
 *   - 守卫 `guard_e2e_pageerror_fixture.mjs` 禁止 spec 裸导入 `test`，
 *     保证「新 spec 自动受保护」，而不是靠自觉。
 *
 * ## 有意的异常怎么办
 *
 * 少数用例确实要制造异常态（后端 500、错误路由等）——那类异常通常由前端
 * catch 住，不该冒泡成 pageerror。若某个用例**确实**预期未捕获异常，用
 * `test.use({ allowedPageErrors: ["..."] })` 显式列出并写明理由；
 * 默认零容忍，豁免要逐个列消息，不接受「整页不检查」的开关。
 */
/**
 * 外部行情 JSONP 统一拦截（#3513）。
 *
 * 根因：`utils/realtimeDataSources.ts` 的行情源（腾讯批量 / 天天基金 / 东财分时
 * 与板块资金流）是 `<script>` 注入式 JSONP，首页温度条、自选大盘条等组件在
 * **几乎所有页面**都会发起。e2e 沙箱不拦的话，JSON 响应被浏览器当脚本执行 →
 * `Unexpected token ':'` 未捕获异常 ×N → pageerror 夹具零容忍把整卡连坐
 * （nightly ~85 个 spec 全线红的主因，run 48224864833 实测）。
 *
 * 逐 spec 打桩不可持续（add-watchlist-modal 等 85 个 spec 都得各写一遍），
 * 收口在公共夹具：auto fixture 在用例体之前装 `context.route`，spec 内后注册
 * 的路由按 Playwright 逆序优先——realtime-polling-lifecycle 等需要真实回调体
 * （`jsonpgz({...})`）的桩形状不受影响。
 *
 * ⚠️ 只拦「外部行情域名」，不碰 `/api/`：计数型断言（page.on("request")）在
 * fulfill 下照常触发，closed-day 的零请求口径语义不变（指数条是否该被休市闸
 * 拦住是产品语义，见 #3513 遗留记录）。
 */
const EXTERNAL_QUOTE_JSONP_RE =
  /qt\.gtimg\.cn|fundcomapi\.tiantianfunds\.com|fundgz\.1234567|eastmoney\.(com|cn)/;

export const test = base.extend<{
  /** 本用例允许出现的 pageerror 原文（默认空＝一条都不许有）。 */
  allowedPageErrors: string[];
  /** 副作用型 auto fixture：用例不消费，只为在收尾时断言。 */
  pageErrorGuard: void;
  /** 副作用型 auto fixture：装外部行情 JSONP 拦截（见上方注释）。 */
  externalQuoteBlocker: void;
}>({
  allowedPageErrors: [],
  externalQuoteBlocker: [
    async ({ context }, use) => {
      // 用**函数谓词**而不是正则：msedge channel（本地无下载版浏览器时的
      // 跑法）实测正则/窄 glob 的 handler 不会被外部 JSONP 请求命中，
      // 函数谓词稳定生效（#3513 定位实验，CI chromium 两者皆可）。
      // 用**函数谓词**而不是正则/窄 glob：本地 msedge channel 实测后者对
      // 外部 JSONP 请求的 handler 不会被命中（#3513 定位实验）；CI chromium
      // 无此怪癖（realtime spec 的窄桩历史生效）。⚠️ msedge 下东财域名仍有
      // 残留穿透（channel 特有），本地跑 e2e 建议装 playwright chromium。
      await context.route(
        url => EXTERNAL_QUOTE_JSONP_RE.test(url.href),
        route =>
          route.fulfill({ contentType: "application/javascript", body: "" })
      );
      await use();
    },
    { auto: true }
  ],

  // auto fixture：每个用例自动挂监听，无需在使用处声明。
  // 依赖 page 意味着即使用例没显式用 page，监听也已经就位。
  pageErrorGuard: [
    async ({ page, allowedPageErrors }, use) => {
      const errors: string[] = [];
      const collect = (error: Error) => errors.push(error.message);
      page.on("pageerror", collect);

      await use();

      page.off("pageerror", collect);
      const unexpected = errors.filter(
        message => !allowedPageErrors.includes(message)
      );
      expect(
        unexpected,
        "页面出现未捕获异常（Vue 会吞掉子组件错误并让 DOM 冻结，内容断言可能假绿）"
      ).toEqual([]);
    },
    { auto: true }
  ]
});
