/**
 * e2e 的 API 桩锚点：**只匹配本机后端**，绝不匹配任意 host 的 `/api/`。
 *
 * ## 为什么必须锚定 host（2026-12-13，源 #3513）
 *
 * 全仓 51 个 spec 都用同一个「兜底桩」拦自家后端：
 *
 *     await page.route(/^https?:\/\/[^/]+\/api\//, ...)   // 回 { data: [], total: 0 }
 *
 * `[^/]+` 是「任意 host」——于是第三方行情接口也被它抢走：
 *
 *     https://push2his.eastmoney.com/api/qt/stock/trends2/get?...
 *                         ^^^^^ 路径里正好有 /api/
 *
 * 结果回的是 JSON，浏览器把这段 JSON 当 `<script>` 执行 ⇒ `Unexpected token ':'`
 * ⇒ pageerror 夹具零容忍 ⇒ 整卡连坐。更要紧的是**夹具的外部行情拦截永远轮不到
 * 生效**：`page.route` 优先于夹具的 `context.route`，请求在 page 层就被吃掉了。
 *
 * 本地实测（msedge + 夹具临时打点，8 个外部 script 请求）：7 个东财请求全在
 * `/api/` 路径上，全部未进夹具 handler，正好等于 7 条报错。
 *
 * ## 用法
 *
 *     import { API_ROUTE } from "./support/api-route";
 *     await page.route(API_ROUTE, async route => { ... });
 *     // 需要更具体的子路径：
 *     await page.route(new RegExp(API_ROUTE.source + "portfolios/"), ...);
 *
 * ⚠️ 别再写成 `/^https?:\/\/[^/]+\/api\//`。守卫
 * `scripts/guard_e2e_api_stub_host.mjs` 会拦（含 4 个变异探针的回归网）。
 *
 * 为什么用常量而不是每个 spec 各写一遍锚定正则：锚定写法要同时容纳
 * `127.0.0.1` 与 `localhost` 加可选端口，79 份手写副本必然漂。host 口径只留这一处，
 * `playwright.config.ts` 的 `BASE_URL` 若换 host（IPv6 / 自定义域名）也只改这里。
 */
export const API_ROUTE = /^https?:\/\/(?:127\.0\.0\.1|localhost)(:\d+)?\/api\//;
