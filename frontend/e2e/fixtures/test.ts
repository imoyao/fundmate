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
export const test = base.extend<{
  /** 本用例允许出现的 pageerror 原文（默认空＝一条都不许有）。 */
  allowedPageErrors: string[];
  /** 副作用型 auto fixture：用例不消费，只为在收尾时断言。 */
  pageErrorGuard: void;
}>({
  allowedPageErrors: [],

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
