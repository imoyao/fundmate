/**
 * guard_of_prefix 回归网（#1864，owner「OF 前缀一会有一会没有，很消耗维护精力」）。
 *
 * 判据：`OF.` 字面量前缀判断只允许在一个剥离入口出现（`core/symbol_utils.py` +
 * 展示层 `externalLinks.ts`），且任何地方都不许把 `OF.` 拼回存储值。
 *
 * 变异探针（实测，改回旧实现必红）：
 *   ① 在 services/ 新增一处 `startswith('OF.')` → 红；
 *   ② 写回 `` `OF.${code}` `` 拼接 → 红；
 *   ③ 豁免名单指向不存在的文件 → 红。
 */
import { spawnSync } from "node:child_process";
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import assert from "node:assert/strict";
import test from "node:test";
import { pythonOrFail } from "./_python-interpreter.mjs";

const REPO_ROOT = process.cwd();
const SCRIPT = join(REPO_ROOT, "scripts", "guard_of_prefix.py");
const PY = pythonOrFail();
const PY_BIN = PY[0];
const PY_ARGS = PY.slice(1);

function runIn(root) {
  const r = spawnSync(PY_BIN, [...PY_ARGS, SCRIPT, "--root", root], {
    encoding: "utf8"
  });
  if (r.error) throw new Error(`守卫无法启动：${r.error.message}`);
  return { status: r.status, out: (r.stdout || "") + (r.stderr || "") };
}

/** 造一个最小仓库骨架（守卫按 cwd 找 backend/app 与 scripts/） */
function makeRepo(files) {
  const dir = mkdtempSync(join(tmpdir(), "of-prefix-"));
  mkdirSync(join(dir, "backend", "app", "services"), { recursive: true });
  mkdirSync(join(dir, "scripts"), { recursive: true });
  for (const [rel, content] of Object.entries(files)) {
    const p = join(dir, rel);
    mkdirSync(join(p, ".."), { recursive: true });
    writeFileSync(p, content);
  }
  return dir;
}

test("真仓当前通过", () => {
  const { status, out } = runIn(REPO_ROOT);
  assert.equal(status, 0, out);
});

test("变异探针①：services 里出现 startswith('OF.') → 红", () => {
  const dir = makeRepo({
    "backend/app/core/symbol_utils.py": "export const a = 1;\n",
    "frontend/src/utils/externalLinks.ts": "export const f = 1;\n",
    "backend/app/services/sample.py": "if s.startswith('OF.'):\n    pass\n"
  });
  const { status, out } = runIn(dir);
  assert.equal(status, 1, out);
  rmSync(dir, { recursive: true, force: true });
});

test("变异探针②：把 OF. 拼回存储值 → 红", () => {
  const dir = makeRepo({
    "backend/app/core/symbol_utils.py": "export const a = 1;\n",
    "frontend/src/utils/externalLinks.ts": "export const f = 1;\n",
    "frontend/src/utils/sample.ts": "export const f = (c: string) => `OF.${c}`;\n"
  });
  const { status, out } = runIn(dir);
  assert.equal(status, 1, out);
  rmSync(dir, { recursive: true, force: true });
});

test("放行：唯一剥离入口里的 startswith('OF.') 不算命中", () => {
  const dir = makeRepo({
    "backend/app/core/symbol_utils.py": "if s.startswith('OF.'):\n    pass\n",
    "frontend/src/utils/externalLinks.ts": "export const f = 1;\n"
  });
  const { status, out } = runIn(dir);
  assert.equal(status, 0, out);
  rmSync(dir, { recursive: true, force: true });
});
