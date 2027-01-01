#!/usr/bin/env node
/**
 * 完整记账页操作集必须走注册表（M29/P3 #4291 / P5 #4293，阻断）。
 *
 * 判据：
 *  1. `manualView/manualEntryModel.ts` 不得重新出现硬编码操作数组/标签表
 *     （STOCK_OP_ORDER / FUND_OP_ORDER / STOCK_OP_LABELS / FUND_OP_LABELS / FUND_OP_ORDER）。
 *  2. 同一目录下不得再声明「操作清单」型常量（`*_OP_ORDER` / `*_OP_LABELS`）。
 *
 * 刻意允许：`OP_FORMS` 这类「操作码 → 表单」的派发映射（不是操作列表，后端目录决定哪些码出现）。
 *
 * 回归网：scripts/tests/guard_manual_operation_catalog.test.js（含变异探针）。
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const MODEL = path.join(
  ROOT,
  'frontend/src/views/asset/investment/manual/manualView/manualEntryModel.ts'
);

const FORBIDDEN_IDENTIFIERS = [
  'STOCK_OP_ORDER',
  'FUND_OP_ORDER',
  'STOCK_OP_LABELS',
  'FUND_OP_LABELS'
];

/** 去除块注释与行注释（避免注释里的旧写法被当成代码，docs 里提到不算违规） */
export function stripComments(src) {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/(^|[^:])\/\/.*$/gm, '$1');
}

/** 纯判据：返回问题列表（空 = 通过） */
export function checkManualCatalogSource(src) {
  const problems = [];
  const code = stripComments(src);
  for (const id of FORBIDDEN_IDENTIFIERS) {
    if (new RegExp(`\\b${id}\\b`).test(code)) {
      problems.push(`manualEntryModel.ts 重新出现硬编码操作数组/标签表标识符：${id}`);
    }
  }
  // 禁止再声明 *_OP_ORDER / *_OP_LABELS 型操作清单常量
  const declared = code.match(/\b(?:const|let|var)\s+([A-Z0-9_]*_OP_(?:ORDER|LABELS))\b/g) || [];
  for (const hit of declared) {
    problems.push(`禁止声明操作清单常量：${hit}`);
  }
  return problems;
}

export function runGuard() {
  if (!fs.existsSync(MODEL)) {
    return { ok: false, problems: [`找不到 ${MODEL}`] };
  }
  const problems = checkManualCatalogSource(fs.readFileSync(MODEL, 'utf8'));
  return { ok: problems.length === 0, problems };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const res = runGuard();
  if (!res.ok) {
    console.error('[guard_manual_operation_catalog] RED:');
    for (const p of res.problems) console.error('  -', p);
    process.exit(1);
  }
  console.log('[guard_manual_operation_catalog] OK：完整记账页操作集由后端目录驱动');
}
