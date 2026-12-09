/**
 * `scripts/check_demo_mode_guard.mjs` 的回归网（node:test）。
 *
 * 演示账户的免登录旁路安全全押在两道闸上：前端 `import.meta.env.DEV` 编译期门禁
 * （production 构建里 tree-shake 掉）+ 本守卫（配置与判定出口）。本网钉五件事：
 *   1. 真实仓库 → 0（当前源码形态必须永远合法）；
 *   2. 自检：`--self-check` 的四态变异矩阵（合法 / prod 配置开闸 / 判定散落 /
 *      demoMode.ts 丢 DEV 门禁）必须全过——它是「守卫真的会红」的证据；
 *   3. 变异：`.env.production` 出现 `VITE_DEMO_MODE=1` → 1；
 *   4. 变异：第二个源码文件直接读 `import.meta.env.VITE_DEMO_MODE` → 1；
 *   5. 失败态：删掉 demoMode.ts → 1（唯一出口消失不得判绿）。
 *
 * ⚠️ 沙箱用例必须 `import { runGuard }` 直调并显式传 `frontend`：CLI 主入口写死
 * 扫真实仓库的 frontend——spawn 指沙箱只会得到「对真仓库的判定」，假绿。
 *
 * CI：由 scripts_test job 的 `node --test "scripts/tests/*.test.js"` 自动收。
 */

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { mkdtempSync, mkdirSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");

const root = join(__dirname, "..", "..");
const script = join(root, "scripts", "check_demo_mode_guard.mjs");

/** 沙箱直调 runGuard：绕开 CLI 主入口写死的 FRONTEND 路径（见文件头 ⚠️）。 */
async function guardSandbox(frontendFiles) {
  const { runGuard } = await import(pathToFileURL(script).href);
  const dir = mkdtempSync(join(tmpdir(), "demo-guard-net-"));
  const frontend = join(dir, "frontend");
  for (const [relPath, text] of Object.entries(frontendFiles)) {
    const target = join(frontend, relPath);
    mkdirSync(join(target, ".."), { recursive: true });
    writeFileSync(target, text, "utf8");
  }
  const problems = runGuard({ frontend });
  rmSync(dir, { recursive: true, force: true });
  return problems;
}

function run(args) {
  return spawnSync(process.execPath, [script, ...(args || [])], {
    cwd: root,
    encoding: "utf8"
  });
}

const GOOD_GATE =
  'export const isDemoMode = import.meta.env.DEV && import.meta.env.VITE_DEMO_MODE === "1";\n';

test("真实仓库形态合法（守卫退出 0）", () => {
  const r = run([]);
  assert.equal(r.status, 0, `stdout=${r.stdout} stderr=${r.stderr}`);
});

test("自检四态变异矩阵全部符合预期", () => {
  const r = run(["--self-check"]);
  assert.equal(r.status, 0, `stdout=${r.stdout} stderr=${r.stderr}`);
  assert.match(r.stdout, /四种形态全部符合预期/);
});

test("变异：.env.production 开演示模式 → 红", async () => {
  const problems = await guardSandbox({
    ".env.production": "VITE_DEMO_MODE=1\n",
    "src/utils/demoMode.ts": GOOD_GATE
  });
  assert.equal(problems.length, 1, `problems=${problems}`);
  assert.match(problems[0], /\.env\.production/);
});

test("变异：判定散落到第二个源码文件 → 红", async () => {
  const problems = await guardSandbox({
    ".env.development": "VITE_DEMO_MODE=1\n",
    "src/utils/demoMode.ts": GOOD_GATE,
    "src/views/explore/index.ts": "const x = import.meta.env.VITE_DEMO_MODE;\n"
  });
  assert.equal(problems.length, 1, `problems=${problems}`);
  assert.match(problems[0], /单一出口/);
});

test("失败态：demoMode.ts 被删除 → 红", async () => {
  const problems = await guardSandbox({
    ".env.development": "VITE_DEMO_MODE=1\n"
  });
  assert.equal(problems.length, 1, `problems=${problems}`);
  assert.match(problems[0], /唯一出口/);
});
