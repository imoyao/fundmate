/**
 * `scripts/pr_create_checked.mjs` 的回归用例。
 *
 * ## WHY 有这份文件
 *
 * 这道本地闸门的作用是「校验不过 ⇒ 根本没有 PR 被创建」。如果它静默放行，
 * 就退回 2026-12-11 那轮四卡 CI 全红的局面：四个 PR 同时栽在同一个 body
 * 形式问题上，却要到 CI 才知道。因此判据重心不是「好 body 能过」，而是
 * **坏 body 必须拿不到 ghArgs**——这才是这个命令存在的意义。
 *
 * 第二层判据：参数透传不能误删。`--author` 是本命令自用参数，剥离时若用
 * `indexOf` 返回 -1 的索引参与过滤，会连带删掉 gh 的第一个参数。
 *
 * ## 怎么跑
 *
 *     node --test "scripts/tests/pr_create_checked.test.js"
 *
 * 依赖：零新依赖、零网络、不调用 gh。
 */

'use strict';

const assert = require('node:assert/strict');
const { test } = require('node:test');

const { preparePrCreate } = require('../pr_create_checked.mjs');

const GOOD = `
## 谁的什么问题

关联 issue：#3569
用户打开探市页看到空图。

## 验收标准

判据：\`vitest run\` 全绿。

## 风险

无风险。

## 替代方案

否决另一方案。
`;

// 2026-12-11 实际踩中的第一处：「风险与替代」合并标题 ⇒ 缺独立替代方案节。
const BAD_SECTION = `
## 谁的什么问题

修复空图。

## 风险与替代

- 风险低：无。
- 替代：另一方案。

## 验收标准

判据：\`vitest run\` 全绿。
`;

// 第二处：四节齐了，但 Refs 落在验收节内被当成无判据条目。
// 守卫分阶段报错——缺节时不算 missingEvidence，故必须两个样本分别钉。
const BAD_EVIDENCE = `
## 谁的什么问题

修复空图。

## 验收标准

判据：\`vitest run\` 全绿。

Refs #3569

## 风险

无风险。

## 替代方案

否决另一方案。
`;

/** 读文件注入：不需要真实临时文件。 */
const read = (body) => () => body;

test('缺 --body-file：不产出 ghArgs', () => {
  const r = preparePrCreate(['--base', 'dev', '--title', 'x'], read(GOOD));
  assert.equal(r.ok, false);
  assert.equal(r.ghArgs, null);
  assert.match(r.message, /--body-file/);
});

test('body 文件读不到：不产出 ghArgs', () => {
  const r = preparePrCreate(['--body-file', '/no/such/pr.md'], () => {
    throw new Error('ENOENT');
  });
  assert.equal(r.ok, false);
  assert.equal(r.ghArgs, null);
  assert.match(r.message, /ENOENT/);
});

test('坏 body：缺替代方案节时绝不产出 ghArgs', () => {
  const r = preparePrCreate(
    ['--body-file', '/tmp/pr.md', '--base', 'dev'],
    read(BAD_SECTION)
  );
  assert.equal(r.ok, false);
  assert.equal(r.ghArgs, null, '校验失败时不得发起创建');
  assert.match(r.message, /替代方案/);
});

test('坏 body：验收节内 Refs 无判据时绝不产出 ghArgs', () => {
  const r = preparePrCreate(
    ['--body-file', '/tmp/pr.md', '--base', 'dev'],
    read(BAD_EVIDENCE)
  );
  assert.equal(r.ok, false);
  assert.equal(r.ghArgs, null);
  assert.match(r.message, /Refs #3569/);
});

test('好 body：原样透传全部 gh 参数（含 --body-file）', () => {
  const argv = [
    '--body-file',
    '/tmp/pr.md',
    '--base',
    'dev',
    '--head',
    'fix/3569',
    '--title',
    'fix: scatter',
  ];
  const r = preparePrCreate(argv, read(GOOD));
  assert.equal(r.ok, true);
  assert.deepEqual(r.ghArgs, [
    'pr',
    'create',
    '--body-file',
    '/tmp/pr.md',
    '--base',
    'dev',
    '--head',
    'fix/3569',
    '--title',
    'fix: scatter',
  ]);
});

test('--author 自用参数被剥离，且不误删首个 gh 参数', () => {
  const r = preparePrCreate(
    [
      '--body-file',
      '/tmp/pr.md',
      '--author',
      'imoyao',
      '--base',
      'dev',
    ],
    read(GOOD)
  );
  assert.equal(r.ok, true);
  assert.deepEqual(r.ghArgs, [
    'pr',
    'create',
    '--body-file',
    '/tmp/pr.md',
    '--base',
    'dev',
  ]);
});

test('draft 走豁免：校验放行但不改变参数透传', () => {
  const r = preparePrCreate(
    ['--body-file', '/tmp/pr.md', '--draft', '--base', 'dev'],
    read('只有标题，没有四问')
  );
  assert.equal(r.ok, true);
  assert.deepEqual(r.ghArgs, [
    'pr',
    'create',
    '--body-file',
    '/tmp/pr.md',
    '--draft',
    '--base',
    'dev',
  ]);
});
