/**
 * guard_mgr_prefix 回归网（经理 `MGR_` 前缀字面量只允许出现在唯一归一处）。
 *
 * 判据：除 4 个豁免文件（`core/constants.py` / `services/common/manager_symbol.py` /
 * `services/manager/manager_code.py` / `utils/productIdentity.ts`）外，生产代码
 * （`backend/app/**` + `frontend/src/**`，排除测试）的**代码**里不得出现 `MGR_` / `MGR%`
 * 字面量；注释 / docstring 不算；拿不到输入（缺 backend/app 或 frontend/src、豁免名单
 * 文件夹不存在）退 2，不得当成通过。
 *
 * 变异探针（改回旧实现必红）：
 *   ① 后端非豁免文件里 `startswith('MGR_')` / `'MGR_' + code` → 红；
 *   ② 前端非豁免组件/模块里 `` `MGR_${bare}` `` / `/^MGR_/i` → 红；
 *   ③ 空目录 / 缺半截骨架 → 2（不得退化成 0）；
 *   ④ 豁免名单文件不存在（`--check-allowlist`）→ 2。
 * 放行探针：docstring / 注释里提 `MGR_`；`backend/tests` 与前端 `__tests__` / `*.spec.ts`；
 *   行内 `mgr-prefix-allow`。
 */
import { spawnSync } from "node:child_process";
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import assert from "node:assert/strict";
import test from "node:test";
import { pythonOrFail } from "./_python-interpreter.mjs";

const REPO_ROOT = process.cwd();
const SCRIPT = join(REPO_ROOT, "scripts", "guard_mgr_prefix.py");
const PY = pythonOrFail();
const PY_BIN = PY[0];
const PY_ARGS = PY.slice(1);

/** 豁免名单那 4 个文件（测试里造骨架用；内容可以是合法的字面量使用）。 */
const ALLOW_FILES = {
  "backend/app/core/constants.py": "MANAGER_SYMBOL_PREFIX = 'MGR_'\n",
  "backend/app/services/common/manager_symbol.py":
    "PREFIX = 'MGR_'\n\ndef has_prefix(s: str) -> bool:\n    return s.startswith(PREFIX)\n",
  "backend/app/services/manager/manager_code.py":
    "def bare(c: str) -> str:\n    return c[4:] if c.upper().startswith('MGR_') else c\n",
  "frontend/src/utils/productIdentity.ts":
    "export const strip = (s: string) => s.replace(/^MGR_/i, '');\n"
};

function runIn(root, extra = []) {
  const r = spawnSync(PY_BIN, [...PY_ARGS, SCRIPT, "--root", root, ...extra], {
    encoding: "utf8"
  });
  if (r.error) throw new Error(`守卫无法启动：${r.error.message}`);
  return { status: r.status, out: (r.stdout || "") + (r.stderr || "") };
}

/** 造一个最小仓库骨架（守卫在 `--root` 下找 backend/app 与 frontend/src）。 */
function makeRepo(files, { dirs = true } = {}) {
  const dir = mkdtempSync(join(tmpdir(), "mgr-prefix-"));
  if (dirs) {
    mkdirSync(join(dir, "backend", "app"), { recursive: true });
    mkdirSync(join(dir, "frontend", "src"), { recursive: true });
  }
  for (const [rel, content] of Object.entries(files)) {
    const p = join(dir, rel);
    mkdirSync(join(p, ".."), { recursive: true });
    writeFileSync(p, content);
  }
  return dir;
}

test("合法最小仓库（字面量只在 4 个豁免文件里）→ 0", () => {
  const dir = makeRepo({
    ...ALLOW_FILES,
    "backend/app/services/foo.py": "def f(x):\n    return x.lower()\n",
    "frontend/src/utils/foo.ts": "export const f = (s: string) => s.toLowerCase();\n"
  });
  const { status, out } = runIn(dir);
  assert.equal(status, 0, out);
  rmSync(dir, { recursive: true, force: true });
});

test("变异探针①：后端非豁免文件出现 startswith('MGR_') → 1（含文件名与行号）", () => {
  const dir = makeRepo({
    ...ALLOW_FILES,
    "backend/app/services/foo.py": "def f(s):\n    return s.upper().startswith('MGR_')\n"
  });
  const { status, out } = runIn(dir);
  assert.equal(status, 1, out);
  assert.match(out, /backend\/app\/services\/foo\.py:2/);
  rmSync(dir, { recursive: true, force: true });
});

test("变异探针①-b：后端拼接 'MGR_' + code → 1", () => {
  const dir = makeRepo({
    ...ALLOW_FILES,
    "backend/app/services/foo.py": "def f(code):\n    return 'MGR_' + code\n"
  });
  const { status, out } = runIn(dir);
  assert.equal(status, 1, out);
  assert.match(out, /backend\/app\/services\/foo\.py:2/);
  rmSync(dir, { recursive: true, force: true });
});

test("变异探针①-c：SQL LIKE 'MGR%' 与 f-string → 1", () => {
  const dir = makeRepo({
    ...ALLOW_FILES,
    "backend/app/services/foo.py":
      "def f(q, code):\n    q.filter(t.c.like('MGR%'))\n    return f'MGR_{code}'\n"
  });
  const { status, out } = runIn(dir);
  assert.equal(status, 1, out);
  assert.match(out, /backend\/app\/services\/foo\.py:2/);
  assert.match(out, /backend\/app\/services\/foo\.py:3/);
  rmSync(dir, { recursive: true, force: true });
});

test("变异探针②：前端 .vue 里模板串 `MGR_${bare}` → 1", () => {
  const dir = makeRepo({
    ...ALLOW_FILES,
    "frontend/src/components/Foo/index.vue":
      '<template>\n  <div>{{ label }}</div>\n</template>\n' +
      "<script setup lang=\"ts\">\n" +
      "const label = (bare: string) => `MGR_${bare}`;\n" +
      "</script>\n"
  });
  const { status, out } = runIn(dir);
  assert.equal(status, 1, out);
  assert.match(out, /frontend\/src\/components\/Foo\/index\.vue:5/);
  rmSync(dir, { recursive: true, force: true });
});

test("变异探针②-b：前端 .ts 里 /^MGR_/i → 1", () => {
  const dir = makeRepo({
    ...ALLOW_FILES,
    "frontend/src/components/Bar/model.ts":
      "const re = /^MGR_/i;\nexport const has = (s: string) => re.test(s);\n"
  });
  const { status, out } = runIn(dir);
  assert.equal(status, 1, out);
  assert.match(out, /frontend\/src\/components\/Bar\/model\.ts:1/);
  rmSync(dir, { recursive: true, force: true });
});

test("放行：Python docstring / 注释里提 MGR_ → 0", () => {
  const dir = makeRepo({
    ...ALLOW_FILES,
    "backend/app/services/foo.py":
      '"""模块 docstring：经理 symbol 是 MGR_<mgr_code>（走 manager_symbol 归一）。"""\n\n' +
      "def f(x):\n" +
      '    """函数 docstring：不要手写 MGR_ 前缀判断。"""\n' +
      "    # 注释里提 MGR_ 不算命中\n" +
      "    return x\n\n" +
      "class C:\n" +
      '    """类 docstring：MGR_ 只在一处。"""\n' +
      "    pass\n"
  });
  const { status, out } = runIn(dir);
  assert.equal(status, 0, out);
  rmSync(dir, { recursive: true, force: true });
});

test("放行：前端 // 、/* */ 、Vue <!-- --> 注释里提 MGR_ → 0", () => {
  const dir = makeRepo({
    ...ALLOW_FILES,
    "frontend/src/components/Foo/index.vue":
      "<!-- 模板注释：经理 symbol 是 MGR_<mgr_code> -->\n" +
      "<template>\n  <div>{{ label }}</div>\n</template>\n" +
      '<script setup lang="ts">\n' +
      "// 经理 MGR_ 前缀统一走 productIdentity\n" +
      "/* 块注释：MGR_ 不要在这里手写 */\n" +
      "const label = 'ok';\n" +
      "</script>\n",
    "frontend/src/utils/foo.ts":
      "// MGR_ 前缀走 productIdentity\nexport const x = 1;\n"
  });
  const { status, out } = runIn(dir);
  assert.equal(status, 0, out);
  rmSync(dir, { recursive: true, force: true });
});

test("放行：backend/tests 与前端测试文件里的 MGR_ 字面量 → 0", () => {
  const dir = makeRepo({
    ...ALLOW_FILES,
    "backend/tests/test_mgr.py": "def test_x():\n    assert f('MGR_abc') == 'MGR_abc'\n",
    "frontend/src/components/__tests__/foo.spec.ts":
      "export const a = (c: string) => `MGR_${c}`;\n",
    "frontend/src/components/foo.test.ts": "const re = /^MGR_/i;\n"
  });
  const { status, out } = runIn(dir);
  assert.equal(status, 0, out);
  rmSync(dir, { recursive: true, force: true });
});

test("放行探针：行内 mgr-prefix-allow 豁免生效 → 0", () => {
  const dir = makeRepo({
    ...ALLOW_FILES,
    "backend/app/services/foo.py":
      "def f(s):\n    return s.startswith('MGR_')  # mgr-prefix-allow: 讲机制本身\n",
    "frontend/src/utils/foo.ts":
      "export const re = /^MGR_/i; // mgr-prefix-allow\n"
  });
  const { status, out } = runIn(dir);
  assert.equal(status, 0, out);
  rmSync(dir, { recursive: true, force: true });
});

test("失败态探针：--root 指向空目录（缺 backend/app 与 frontend/src）→ 2", () => {
  const dir = makeRepo({}, { dirs: false });
  const { status, out } = runIn(dir);
  assert.equal(status, 2, out);
  assert.match(out, /输入缺失，结论不可信/);
  rmSync(dir, { recursive: true, force: true });
});

test("失败态探针：缺 frontend/src（只有 backend/app）→ 2", () => {
  const dir = mkdtempSync(join(tmpdir(), "mgr-prefix-"));
  mkdirSync(join(dir, "backend", "app"), { recursive: true });
  const { status, out } = runIn(dir);
  assert.equal(status, 2, out);
  assert.match(out, /输入缺失，结论不可信/);
  rmSync(dir, { recursive: true, force: true });
});

test("失败态探针：豁免名单文件不存在 → 2（--check-allowlist 强制校验）", () => {
  const dir = makeRepo({
    "backend/app/services/foo.py": "x = 1\n",
    "frontend/src/utils/foo.ts": "export const x = 1;\n"
  });
  const { status, out } = runIn(dir, ["--check-allowlist"]);
  assert.equal(status, 2, out);
  assert.match(out, /豁免名单指向的文件不存在/);
  rmSync(dir, { recursive: true, force: true });
});

test("豁免名单齐全 + --check-allowlist → 0", () => {
  const dir = makeRepo({
    ...ALLOW_FILES,
    "backend/app/services/foo.py": "x = 1\n"
  });
  const { status, out } = runIn(dir, ["--check-allowlist"]);
  assert.equal(status, 0, out);
  rmSync(dir, { recursive: true, force: true });
});

test("--report 不改退出码：有命中仍退 1，无命中退 0", () => {
  const bad = makeRepo({
    ...ALLOW_FILES,
    "backend/app/services/foo.py": "x = 'MGR_' + 'a'\n"
  });
  const r1 = runIn(bad, ["--report"]);
  assert.equal(r1.status, 1, r1.out);
  rmSync(bad, { recursive: true, force: true });

  const ok = makeRepo({ ...ALLOW_FILES });
  const r2 = runIn(ok, ["--report"]);
  assert.equal(r2.status, 0, r2.out);
  rmSync(ok, { recursive: true, force: true });
});
