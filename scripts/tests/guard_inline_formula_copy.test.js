/**
 * guard_inline_formula_copy 回归网（#1864，owner「我不喜欢页面那么多解释性文字」）。
 *
 * 三组样本：
 *   · **命中**：可见文本里常驻 A = B + C（真机就是 `ProductProfitPanel` 的
 *     `累计已实现 = 分红 + 落袋 − 释放成本` 那一条）；
 *   · **放行**：悬停插槽里的公式（`BasisTip` / `el-tooltip`）、`title` 属性里的公式、
 *     注释里的公式、行内 `formula-copy-allow` 豁免；
 *   · **变异探针**：逐个拆掉判据的一条腿（不剥悬停块 / 不剥属性 / 不剥比较运算符 /
 *     去掉行内豁免），每条都必须让「该红」的样本转红或「该绿」的转绿。
 */
import { spawnSync } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import assert from "node:assert/strict";
import test from "node:test";
import { pythonOrFail } from "./_python-interpreter.mjs";

const ROOT = process.cwd();
const SCRIPT = join(ROOT, "scripts", "guard_inline_formula_copy.py");
const PY = pythonOrFail();
const PY_BIN = PY[0];
const PY_ARGS = PY.slice(1);

function run(paths) {
  const r = spawnSync(PY_BIN, [...PY_ARGS, SCRIPT, ...paths], {
    encoding: "utf8"
  });
  if (r.error) throw new Error(`守卫无法启动：${r.error.message}`);
  if (r.status === 2) throw new Error(`守卫拿不到输入：\n${r.stdout || ""}`);
  return { status: r.status, out: (r.stdout || "") + (r.stderr || "") };
}

function guard(templateBody) {
  const dir = mkdtempSync(join(tmpdir(), "formula-copy-"));
  const p = join(dir, "sample.vue");
  writeFileSync(
    p,
    `<template>\n${templateBody}\n</template>\n`,
    "utf8"
  );
  return run([p]);
}

test("命中的是「等式 + 运算符」的常驻文字（真机形态）", () => {
  const r = guard(
    "<p>累计已实现 = 分红 + 落袋 − 释放成本，不含浮动盈亏</p>"
  );
  assert.equal(r.status, 1);
  assert.match(r.out, /公式式解释文字/);
});

test("短标签 `A = B` 不算公式（数据映射，不是解释）", () => {
  const r = guard("<p>金额 = ¥1,200</p>");
  assert.equal(r.status, 0);
});

test("悬停插槽里的公式放行（BasisTip / el-tooltip，不是常驻文字）", () => {
  const tip = guard(
    '<BasisTip text="累计已实现 = 分红 + 落袋 − 释放成本" />'
  );
  assert.equal(tip.status, 0);
  const ep = guard(
    '<el-tooltip content="x"><span>\n累计已实现 = 分红 + 落袋 − 释放成本\n</span></el-tooltip>'
  );
  assert.equal(ep.status, 0);
});

test("属性里的公式放行（title / aria-label 是悬停与读屏文案）", () => {
  const r = guard(
    '<span title="占比 = 本行市值 ÷ 全部展示行的市值之和">占比</span>'
  );
  assert.equal(r.status, 0);
});

test("注释里的公式放行（讲机制本身）", () => {
  const r = guard(
    "<!-- 累计已实现 = 分红 + 落袋 − 释放成本，这里只是说明 -->\n<p>已实现</p>"
  );
  assert.equal(r.status, 0);
});

test("行内 formula-copy-allow 豁免生效", () => {
  const r = guard(
    "<p>累计已实现 = 分红 + 落袋 − 释放成本 <!-- formula-copy-allow --></p>"
  );
  assert.equal(r.status, 0);
});

test("三元表达式里的 === 不误判成公式（变异探针：去掉比较运算符剥离就红）", () => {
  const r = guard(
    '{{ row.pct === null ? "未设" : format(row.pct) + "%" }}'
  );
  assert.equal(r.status, 0);
});

test("不剥标签属性就误报（探针证明「剥属性」这一条腿是必需的）", () => {
  const r = guard(
    '<span title="占比 = 本行市值 ÷ 合计">占比</span>'
  );
  assert.equal(r.status, 0);
  // 同一段文字放到可见位置就必须红 —— 证明判据不是「恒绿」
  const visible = guard("<span>占比 = 本行市值 ÷ 合计</span>");
  assert.equal(visible.status, 1);
});

test("真实仓库当前为绿（收口后不得再有常驻公式文字）", () => {
  const r = run([]);
  assert.equal(r.status, 0, r.out);
});
