#!/usr/bin/env node
/**
 * 编辑交易「唯一入口」守卫（2026-12-24）。
 *
 * 为什么需要它：用户的原话是「请确保这个编辑框的所有编辑都使用同一个弹框，
 * 否则可能会有多处遗漏」。当前全仓只有一套 `TransactionEditDialog` + 一个
 * `updateLedgerTransaction` 调用点，但「新增第二个编辑表单」不会让任何测试变红——
 * 它会安静地长出一条旁路，直到两边字段 / 口径分叉。
 *
 * 判据（三条，任一不满足即红）：
 * 1. `frontend/src` 里 `updateLedgerTransaction(` 的**调用点**只能是
 *    `components/TransactionTable/transactionEdit/useTransactionEditForm.ts`
 *    （`api/ledger.ts` 是定义，测试文件不参与判据）；
 * 2. 给 `TransactionTable` 传 `show-edit` / `show-delete` 的文件只能是表格形态包装
 *    `WithActions.vue`（宿主一律通过它拿行操作）；
 * 3. 渲染 `<TransactionEditDialog>` 的宿主只能是 `TransactionActionProvider.vue`
 *    （表格 / 时间线共用的唯一弹窗宿主）；
 * 4. 宿主不得直接渲染裸 `<TransactionTable>`——裸表格不会自动接行操作，
 *    产品详情页就是这么漏掉编辑删除的；正解是 `TransactionTableWithActions`。
 *
 * 边界：判据是**静态字符串**的，不解析模板 / 别名；`showEdit` 这类 prop 名不在判据内
 * （它只在组件内部使用，新增入口仍会落进第 1 条）。
 *
 * 回归网：`scripts/tests/guard_transaction_edit_single_source.test.js`
 * 用法：`node scripts/guard_transaction_edit_single_source.mjs [--root <dir>]`
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));

/** 唯一允许调用 PATCH 的文件（已随编辑弹窗迁入 TransactionTable 共享目录） */
export const CALL_FILE =
  "frontend/src/components/TransactionTable/transactionEdit/useTransactionEditForm.ts";

/** 唯一允许给 TransactionTable 传 show-edit / show-delete 的地方 */
export const SHOW_EDIT_ALLOW = new Set([
  // 表格组件内部把 show-edit 转给操作列 / 详情面板，不是「入口」
  "frontend/src/components/TransactionTable/index.vue",
  // 表格形态的包装组件：宿主一律通过它拿行操作
  "frontend/src/components/TransactionTable/WithActions.vue"
]);

/**
 * 唯一允许直接渲染裸 `<TransactionTable>` 的地方。
 *
 * 这条是「产品详情页漏接编辑删除」的机器判据：宿主只要用裸表格，就**必须自己**
 * 再写一遍弹窗 / 删除 / 刷新（历史上正是这么漏的）；统一走 `TransactionTableWithActions`
 * 才能保证行操作一定接上。新增宿主的正解是 import `WithActions.vue`，不是裸表格。
 */
export const RAW_TABLE_ALLOW = new Set([
  "frontend/src/components/TransactionTable/WithActions.vue"
]);

/** 唯一允许渲染 TransactionEditDialog 的宿主（无渲染 provider，表格 / 时间线共用） */
export const DIALOG_HOST_ALLOW = new Set([
  "frontend/src/components/TransactionTable/TransactionActionProvider.vue"
]);

const CALL_RE = /\bupdateLedgerTransaction\s*\(/;
const SHOW_EDIT_RE = /\bshow-edit\b/;
const DIALOG_RE = /<TransactionEditDialog\b/;
// `\b` 保证 `<TransactionTableWithActions` 不会命中（`e` 与 `W` 之间没有词边界）
const RAW_TABLE_RE = /<TransactionTable\b/;

function walk(dir, out = []) {
  if (!fs.existsSync(dir)) return out;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else if (/\.(vue|ts|tsx|js|mjs)$/.test(entry.name)) out.push(full);
  }
  return out;
}

function rel(root, file) {
  return path.relative(root, file).split(path.sep).join("/");
}

function isTestFile(relPath) {
  return (
    relPath.includes("/__tests__/") ||
    /\.spec\.[cm]?[jt]sx?$/.test(relPath) ||
    /\.test\.[cm]?[jt]sx?$/.test(relPath)
  );
}

/**
 * 扫描一个仓库根目录，返回违规清单与统计。
 * 导出给回归网直接调用（不必 spawn 子进程）。
 */
export function scan(root) {
  const srcRoot = path.join(root, "frontend", "src");
  const files = walk(srcRoot);
  const violations = [];
  const callFiles = [];

  for (const file of files) {
    const relPath = rel(root, file);
    if (isTestFile(relPath)) continue;
    const text = fs.readFileSync(file, "utf8");

    // `api/ledger.ts` 是函数定义，不是调用点
    if (
      relPath !== "frontend/src/api/ledger.ts" &&
      CALL_RE.test(text)
    ) {
      callFiles.push(relPath);
    }
    if (SHOW_EDIT_RE.test(text) && !SHOW_EDIT_ALLOW.has(relPath)) {
      violations.push(`${relPath} 传了 show-edit，但不在已知入口名单里`);
    }
    if (DIALOG_RE.test(text) && !DIALOG_HOST_ALLOW.has(relPath)) {
      violations.push(`${relPath} 渲染了 TransactionEditDialog，但不在已知宿主名单里`);
    }
    if (RAW_TABLE_RE.test(text) && !RAW_TABLE_ALLOW.has(relPath)) {
      violations.push(
        `${relPath} 直接渲染了裸 TransactionTable；请改用 TransactionTableWithActions，否则行操作会漏接`
      );
    }
  }

  if (!callFiles.includes(CALL_FILE)) {
    violations.push(`找不到唯一调用点 ${CALL_FILE}（弹窗被删或调用被搬走？）`);
  }
  for (const file of callFiles) {
    if (file !== CALL_FILE) {
      violations.push(`${file} 直接调用了 updateLedgerTransaction，绕过了统一弹窗`);
    }
  }

  return {
    violations,
    stats: { files: files.length, callFiles }
  };
}

function main() {
  const args = process.argv.slice(2);
  const rootIndex = args.indexOf("--root");
  const root =
    rootIndex >= 0 && args[rootIndex + 1]
      ? path.resolve(args[rootIndex + 1])
      : path.resolve(HERE, "..");

  const { violations, stats } = scan(root);
  if (violations.length) {
    console.error("ERROR: 编辑交易入口不唯一 / 有未接线的入口");
    console.error(`      扫描 ${stats.files} 个文件，调用点: ${stats.callFiles.join(", ") || "(无)"}`);
    for (const item of violations) console.error(`  - ${item}`);
    console.error(
      "\n      正解：复用 TransactionEditDialog；确需新增宿主时，先把文件加进" +
        " scripts/guard_transaction_edit_single_source.mjs 的名单并在 PR 里说明。"
    );
    process.exit(1);
  }
  console.log(`OK: 编辑交易入口唯一（扫描 ${stats.files} 个文件）`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main();
}
