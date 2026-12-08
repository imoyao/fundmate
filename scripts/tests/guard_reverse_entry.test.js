/**
 * guard_reverse_entry 回归网（2026-12-04 导入链路走查）。
 *
 * 判据要防的是「识别成功后底栏只剩导入按钮，用户想重来只能切 tab 走副作用」。
 * 因此样本分三组：
 *   · **命中样本**：#3442 修复前的 OcrImportModal 底栏形状（v-if 启动 / v-else 结果，
 *     结果态无反向入口）；
 *   · **放行样本**：补了「重新识别」的真实修法，以及对照组件 RecognizerImportModal
 *     的形态；
 *   · **变异探针**：逐条拆掉判据的一条腿——文案换成非反向词、v-else 改 else-if、
 *     启动词改成「上一步」、行内豁免——每一条都必须让「该红的样本」转绿或反之。
 *     这些探针是防「守卫被放宽成永远绿」的唯一手段，缺一不可。
 *
 * 真实文件样本钉住当前仓库形态：带修复的 OcrImportModal 必须绿。若守卫合入时
 * #3442 的修复不在（合并顺序错误），这条会直接红——正是我们想要的护栏。
 */
import { spawnSync } from "node:child_process";
import { pythonOrFail } from "./_python-interpreter.mjs";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import assert from "node:assert/strict";
import test from "node:test";

const ROOT = process.cwd();
const SCRIPT = join(ROOT, "scripts", "guard_reverse_entry.py");
const REAL_FILE = join(
  ROOT,
  "frontend/src/components/QuickEntry/OcrImportModal.vue"
);

const PY = pythonOrFail();
const PY_BIN = PY[0];
const PY_ARGS = PY.slice(1);

function run(paths, extraArgs = []) {
  const r = spawnSync(
    PY_BIN,
    [...PY_ARGS, SCRIPT, ...extraArgs, ...paths],
    { encoding: "utf8" }
  );
  if (r.error) {
    throw new Error(`守卫脚本无法启动（${PY_BIN}）：${r.error.message}`);
  }
  if (r.status === 2) {
    throw new Error(
      `守卫脚本拿不到输入（status=2）：\n${r.stdout || ""}\n${r.stderr || ""}`
    );
  }
  return { status: r.status, out: (r.stdout || "") + (r.stderr || "") };
}

/** 样本写到仓外 tmpdir：不命中任何仓库白名单，测的是判据本身 */
function guard(content, extraArgs = []) {
  const dir = mkdtempSync(join(tmpdir(), "reverse-entry-"));
  const p = join(dir, "sample.vue");
  writeFileSync(p, content, "utf8");
  return run([p], extraArgs);
}

function footerSample(buttons) {
  return `<template>
  <el-dialog class="ai-import">
    <template #footer>
      <el-button @click="close">取消</el-button>
${buttons}
    </template>
  </el-dialog>
</template>`;
}

const START = `      <el-button v-if="candidates.length === 0" type="primary" @click="recognize">开始识别</el-button>`;
const RESULT = `      <el-button v-else type="primary" @click="importSelected">导入选中（2）</el-button>`;
const RETRY = `      <el-button @click="resetForRetry">重新识别</el-button>`;

const BROKEN = footerSample(`${START}\n${RESULT}`);
const FIXED = footerSample(`${START}\n${RETRY}\n${RESULT}`);

// ─────────────────────────── 命中 / 放行 ───────────────────────────

test("命中：修复前的 OcrImportModal 底栏——结果态只有「导入选中」", () => {
  const { status, out } = guard(BROKEN);
  assert.equal(status, 1, `应判红，实际 exit=${status}\n${out}`);
  assert.match(out, /结果态无反向入口/);
  assert.match(out, /开始识别/);
  assert.match(out, /导入选中/);
});

test("放行：修复后结果态补了「重新识别」", () => {
  const { status, out } = guard(FIXED);
  assert.equal(status, 0, `应放行，实际 exit=${status}\n${out}`);
});

test("放行：对照组件 RecognizerImportModal 形态（重新识别 + 确认进草稿）", () => {
  const sample = footerSample(
    `${START}\n      <el-button @click="resetPreview">重新识别</el-button>\n` +
      `      <el-button type="primary" @click="saveDraft">确认进草稿（2）</el-button>`
  );
  const { status, out } = guard(sample);
  assert.equal(status, 0, `应放行，实际 exit=${status}\n${out}`);
});

test("元：报错行号必须指到启动按钮那一行（行号错 = 判据查不到）", () => {
  const { out } = guard(BROKEN);
  const line = BROKEN.split("\n").findIndex(ln => ln.includes("开始识别")) + 1;
  assert.match(out, new RegExp(`sample\\.vue:${line}\\b`), out);
});

// ─────────────────────────── 变异探针 ───────────────────────────

test("变异·文案：把「重新识别」换成非反向词必须转红", () => {
  const sample = footerSample(
    `${START}\n      <el-button @click="loadMore">导入更多</el-button>\n${RESULT}`
  );
  const { status, out } = guard(sample);
  assert.equal(status, 1, `应判红，实际 exit=${status}\n${out}`);
});

test("变异·函数：文案不含反向词但 @click 绑 reset* 必须放行", () => {
  // 反向入口可能用「清空 / 重来」这类不含标准反向词的文案，靠函数名兜住
  const sample = footerSample(
    `${START}\n      <el-button @click="resetPreview">清空</el-button>\n${RESULT}`
  );
  const { status, out } = guard(sample);
  assert.equal(status, 0, `应放行，实际 exit=${status}\n${out}`);
});

test("变异·配对：v-else 改成 v-else-if 后不再是一对，必须放行", () => {
  const sample = footerSample(
    `${START}\n` +
      `      <el-button v-else-if="candidates.length > 0" type="primary" @click="importSelected">导入选中（2）</el-button>`
  );
  const { status, out } = guard(sample);
  assert.equal(status, 0, `应放行，实际 exit=${status}\n${out}`);
});

test("变异·启动词：把「开始识别」换成「上一步」后不命中", () => {
  const sample = footerSample(
    `      <el-button v-if="step > 0" @click="prev">上一步</el-button>\n${RESULT}`
  );
  const { status, out } = guard(sample);
  assert.equal(status, 0, `应放行，实际 exit=${status}\n${out}`);
});

test("变异·豁免：reverse-entry-guard-allow 只在本行或相邻行生效", () => {
  const withAllow = footerSample(
    `${START}\n      <!-- reverse-entry-guard-allow: 反向入口在步骤条 -->\n${RESULT}`
  );
  assert.equal(guard(withAllow).status, 0, "相邻行豁免应生效");
  const farAllow = `<!-- reverse-entry-guard-allow: 离得太远 -->\n${footerSample(`${START}\n${RESULT}`)}`;
  assert.equal(guard(farAllow).status, 1, "隔了整个 template 的注释不得生效");
});

// ─────────────────────────── 真实文件 ───────────────────────────

test("真实文件：带修复的 OcrImportModal 全仓形态必须通过", () => {
  const r = run([REAL_FILE]);
  assert.equal(r.status, 0, `应放行，实际 exit=${r.status}\n${r.out}`);
});
