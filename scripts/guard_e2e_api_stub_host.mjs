#!/usr/bin/env node
/**
 * scripts/guard_e2e_api_stub_host.mjs —— e2e 的 `page.route` API 桩必须锚定自己的 host。
 *
 * ## 为什么（2026-12-13，源 #3513）
 *
 * nightly e2e 长期红在 `Unexpected token ':'`（pageerror 夹具零容忍把整卡连坐）。
 * 夹具里早就把外部行情域名（腾讯 / 天天基金 / 东财）收口拦截了，可报错照旧。
 * 定位实验（本地 msedge + 夹具临时打点，8 个外部 script 请求）：
 *
 *   script  matched=true  https://qt.gtimg.cn/q=...                      → HIT（被夹具拦）✅
 *   script  matched=true  https://push2his.eastmoney.com/api/qt/...      → 未进夹具 ❌ ×7
 *
 * 7 个未拦的正好等于 7 条 `Unexpected token ':'`。差别只有一个：**路径里有 `/api/`**。
 * spec 里的兜底桩写的是
 *
 *     await page.route(/^https?:\/\/[^/]+\/api\//, ...)   // 返回 { data: [], total: 0 }
 *
 * `[^/]+` 是「任意 host」⇒ 第三方 `https://push2his.eastmoney.com/api/qt/...` 也被它
 * 抢走，回了 JSON；浏览器把这段 JSON 当 `<script>` 执行 ⇒ 语法错误 ⇒ pageerror。
 * page 级路由优先于夹具的 context 级路由，所以夹具**永远没有机会**。
 *
 * 这不是「域名清单漏了一个」——把那 4 个域名换成正则更宽也修不掉，因为问题在
 * **桩的作用域**，不在拦截清单。全仓 52 个 spec / 79 处同形（2026-12-13 实测）。
 *
 * ## 判据（只查客观形态，不判断某个桩写得对不对）
 *
 * 扫 `frontend/e2e/**\/*.ts`，源码里出现 host 通配的 API 桩即拦：
 *   - `https?:\/\/[^/]+\/api\/`             —— 锚定开头但 host 任意（实测误伤源）
 *   - `page.route("**\/api\/**"`            —— 裸 catch-all glob，`**\/` 同样跨 host
 * 放行锚定写法的任意等价形式（`127\.0\.0\.1` / `localhost` + 可选端口）。
 *
 * ## 未覆盖边界（如实登记，别当它更严格）
 *
 * - **不判 glob 带具体路径的桩**（如 `**\/api/products/trend/**`）：`**\/` 理论上也跨
 *   host，但路径足够具体，与外部行情实际 URL 不重叠；拦它要改 60+ 处且属推测性风险。
 * - **不判 `_stubApi` 这类封装内部的正则**：只看字面量，封装里若用 `[^/]+` 拼正则漏。
 * - **不判夹具的外部行情拦截是否还在**：那是 `guard_e2e_pageerror_fixture.mjs` 的事。
 * - 拿不到 spec ⇒ exit 2（结论不可信，不得判绿）。
 *
 * 用法：
 *   node scripts/guard_e2e_api_stub_host.mjs
 *   # 回归网沙箱：E2E_API_GUARD_DIR=<dir> node scripts/guard_e2e_api_stub_host.mjs
 *
 * 退出码：0 = 通过；1 = 命中违规；2 = 拿不到可信输入。
 */

import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const E2E_DIR = process.env.E2E_API_GUARD_DIR
  ? resolve(process.env.E2E_API_GUARD_DIR)
  : join(ROOT, "frontend", "e2e");

/**
 * host 通配的 API 桩：源码里的字面量 `/^https?:\/\/[^/]+\/api\//`。
 * 用 `includes` 而不是正则——这段要在正则里表示「字符串里的反斜杠」，
 * 转义层数多了必然写错，写错了就是静默放行（假绿）。
 */
const WILDCARD_HOST_API = "https?:\\/\\/[^/]+\\/api\\/";
/** 裸 catch-all glob：`**\/api\/**` 作为 route 首参。 */
const BARE_API_GLOB = /route\(\s*["'`]\*\*\/api\/\*\*["'`]/;

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    const st = statSync(full);
    if (st.isDirectory()) {
      if (!entry.startsWith(".") && entry !== "node_modules" && entry !== "test-results") {
        walk(full, out);
      }
    } else if (entry.endsWith(".ts")) {
      out.push(full);
    }
  }
  return out;
}

let files;
try {
  files = walk(E2E_DIR);
} catch (error) {
  console.error(
    `[e2e-api-stub] 拿不到可信输入：${error instanceof Error ? error.message : String(error)}`
  );
  process.exit(2);
}
if (files.length === 0) {
  console.error(`[e2e-api-stub] ${E2E_DIR} 下没有 .ts，结论不可信`);
  process.exit(2);
}

const violations = [];
for (const file of files) {
  const source = readFileSync(file, "utf8");
  const rel = file.slice(ROOT.length + 1).replaceAll("\\", "/");
  const lines = source.split(/\r?\n/);
  lines.forEach((line, idx) => {
    // 注释行放行：文档要能自由引用反例（含本脚本头部就是这么写的）。
    // 只跳过**整行注释**，行尾注释仍算——桩参数在行内。
    const trimmed = line.trimStart();
    if (trimmed.startsWith("*") || trimmed.startsWith("//") || trimmed.startsWith("/*")) {
      return;
    }
    if (line.includes(WILDCARD_HOST_API)) {
      violations.push(
        `${rel}:${idx + 1} host 通配的 /api/ 桩（会把第三方 */api/* 抢走当自家后端）`
      );
    }
    if (BARE_API_GLOB.test(line)) {
      violations.push(`${rel}:${idx + 1} 裸 catch-all \`**/api/**\` 桩（跨 host）`);
    }
  });
}

if (violations.length) {
  console.error(`[e2e-api-stub] 发现 ${violations.length} 处 host 通配的 API 桩：`);
  for (const v of violations.slice(0, 40)) console.error(`  - ${v}`);
  if (violations.length > 40) console.error(`  … 其余 ${violations.length - 40} 处省略`);
  console.error(
    '\n修法：host 段锚定到本机 —— /^https?:\\/\\/(?:127\\.0\\.0\\.1|localhost)(:\\d+)?\\/api\\//'
  );
  console.error("理由与实测证据见本脚本头部注释（源 #3513）。");
  process.exit(1);
}

console.log(
  `[e2e-api-stub] OK：${files.length} 个 e2e .ts 的 API 桩均锚定本机 host，不会抢第三方 */api/*。`
);
