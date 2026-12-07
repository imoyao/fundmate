#!/usr/bin/env node
/**
 * scripts/guard_e2e_pageerror_fixture.mjs —— e2e 未捕获异常守卫的**接线**闸门。
 *
 * 背景（2026-12-07，源 #3467）
 *   策略诊断卡曾整卡停渲染：后端 200 + 164 条数据，前端模板 `value.toFixed()`
 *   抛错，Vue 只 warn、DOM 冻结，内容断言恰好停在出错那一步 ⇒ 假绿。
 *   修复是给 e2e 公共夹具 `frontend/e2e/fixtures/test.ts` 挂 auto fixture，
 *   每个用例无条件收集并断言 `pageerror` 为空。
 *
 * 本守卫拦的是「夹具接线被绕开/被掏空」——光有夹具文件不等于生效：
 *   1. 任何 `e2e/*.spec.ts` 从 `@playwright/test` **值导入** `test` ⇒ 拦。
 *      这类用例完全绕过公共夹具，正是新用例最容易走的路。
 *      （纯 `import type { Page }` 与内联 `import("@playwright/test").Page`
 *       是类型标注、不涉及 test 对象，放行。）
 *   2. 夹具文件必须同时具备：从 `@playwright/test` 导入 base、导出 `test`、
 *      `{ auto: true }`、`page.on("pageerror"`、收尾断言。缺任一 ⇒ 拦
 *      （防有人把 auto fixture 删掉、只留一个空壳 test 让守卫静默绿）。
 *   3. 扫不到任何 spec 或夹具文件 ⇒ exit 2（拿不到可信输入，不得判绿）。
 *
 * 判据只查**客观接线**，不判断某个用例是否真的需要豁免；豁免通过公共夹具的
 * `allowedPageErrors` 逐条列消息实现，不在这里开白名单后门。
 *
 * 用法：
 *   node scripts/guard_e2e_pageerror_fixture.mjs
 *   # 回归网沙箱：E2E_GUARD_SPEC_DIR=<dir> E2E_GUARD_FIXTURE=<file> node scripts/guard_e2e_pageerror_fixture.mjs
 *
 * 退出码：0 = 通过；1 = 接线违规；2 = 拿不到可信输入。
 */

import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const SPEC_DIR = process.env.E2E_GUARD_SPEC_DIR
  ? resolve(process.env.E2E_GUARD_SPEC_DIR)
  : join(ROOT, "frontend", "e2e");
const FIXTURE = process.env.E2E_GUARD_FIXTURE
  ? resolve(process.env.E2E_GUARD_FIXTURE)
  : join(SPEC_DIR, "fixtures", "test.ts");

/** 值导入 test：import { test, ... } from "@playwright/test"；type-only 不算。 */
const RAW_TEST_IMPORT = /import\s*\{([^}]*)\}\s*from\s*["']@playwright\/test["']/g;

/** 夹具必须具备的接线片段（防掏空）。 */
const FIXTURE_REQUIREMENTS = [
  [/import\s*\{[^}]*\btest\b[^}]*as\s+base[^}]*\}|import\s*\{[^}]*\btest\b[^}]*\}\s*from\s*["']@playwright\/test["']/, "从 @playwright/test 取 base test"],
  [/export\s*\{\s*expect\s*\}|export\s+const\s+test\s*=/, "导出公共 test / expect"],
  [/auto\s*:\s*true/, "auto fixture（用例无需显式请求）"],
  [/page\s*\.\s*on\(\s*["']pageerror["']/, '监听 page.on("pageerror")'],
  [/toEqual\(\s*\[\s*\]/, "收尾断言为空数组"],
];

function specFiles(dir) {
  const out = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    const st = statSync(full);
    if (st.isDirectory()) {
      if (entry !== "fixtures" && entry !== "support" && !entry.startsWith(".")) {
        out.push(...specFiles(full));
      }
    } else if (entry.endsWith(".spec.ts")) {
      out.push(full);
    }
  }
  return out;
}

function unwrapError(fn) {
  try {
    return fn();
  } catch (error) {
    console.error(`[e2e-pageerror] 拿不到可信输入：${error instanceof Error ? error.message : String(error)}`);
    process.exit(2);
  }
}

const specs = unwrapError(() => specFiles(SPEC_DIR));
if (specs.length === 0) {
  console.error(`[e2e-pageerror] ${SPEC_DIR} 下没有 spec，结论不可信`);
  process.exit(2);
}

const violations = [];
for (const file of specs) {
  const source = readFileSync(file, "utf8");
  for (const match of source.matchAll(RAW_TEST_IMPORT)) {
    const clause = match[1] ?? "";
    // 整条 import 带 type 前缀 = 纯类型导入，放行
    if (/^\s*type\s/.test(clause)) continue;
    if (/\btest\b/.test(clause)) {
      violations.push(`${file}: 从 @playwright/test 值导入 test，绕过公共夹具`);
    }
  }
}

const fixtureSource = unwrapError(() => readFileSync(FIXTURE, "utf8"));
for (const [pattern, label] of FIXTURE_REQUIREMENTS) {
  if (!pattern.test(fixtureSource)) {
    violations.push(`${FIXTURE}: 缺少「${label}」`);
  }
}

if (violations.length) {
  console.error(`[e2e-pageerror] 发现 ${violations.length} 处接线违规：`);
  for (const v of violations) console.error(`  - ${v}`);
  process.exit(1);
}

console.log(`[e2e-pageerror] OK：${specs.length} 个 spec 全部走公共夹具，pageerror 断言已接线。`);
