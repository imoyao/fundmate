/**
 * `scripts/guard_e2e_api_stub_host.mjs` 的回归网（node:test）。
 *
 * 守卫的价值全在「写错会红」。本网钉五件事：
 *   1. 干净沙箱（锚定本机 host 的桩）→ 0；
 *   2. 变异：改回 `[^/]+` host 通配 → 1（就是 #3513 的真实误伤形态）；
 *   3. 变异：换成裸 `**\/api\/**` catch-all → 1；
 *   4. 失败态：扫不到任何 .ts → 2（结论不可信不得判绿）；
 *   5. 灵敏度：`**\/api\/products\/trend\/**` 这类带具体路径的 glob **不**误伤 → 0。
 *      这类写法全仓 60+ 处，误伤会让守卫天天红、最终被关掉。
 *
 * CI：由 scripts_test job 的 `node --test "scripts/tests/*.test.js"` 自动收。
 */

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { mkdtempSync, mkdirSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");

const root = join(__dirname, "..", "..");
const script = join(root, "scripts", "guard_e2e_api_stub_host.mjs");

const ANCHORED = String.raw`await page.route(/^https?:\/\/(?:127\.0\.0\.1|localhost)(:\d+)?\/api\//, r => r.fulfill({ json: {} }));`;
const WILDCARD = String.raw`await page.route(/^https?:\/\/[^/]+\/api\//, r => r.fulfill({ json: {} }));`;
const BARE_GLOB = 'await page.route("**/api/**", r => r.fulfill({ json: {} }));';
const NARROW_GLOB = 'await page.route("**/api/products/trend/**", r => r.fulfill({ json: {} }));';

function sandbox(files) {
  const dir = mkdtempSync(join(tmpdir(), "e2e-api-stub-"));
  const e2e = join(dir, "e2e");
  mkdirSync(e2e);
  for (const [name, body] of Object.entries(files)) {
    writeFileSync(join(e2e, name), body, "utf8");
  }
  return { dir, e2e };
}

function run(dir) {
  const childEnv = { ...process.env };
  delete childEnv.E2E_API_GUARD_DIR;
  if (dir) childEnv.E2E_API_GUARD_DIR = dir;
  return spawnSync(process.execPath, [script], {
    cwd: root,
    env: childEnv,
    encoding: "utf8",
    shell: false,
  });
}

test("干净沙箱：锚定本机 host 的桩 → 0", () => {
  const { dir, e2e } = sandbox({ "ok.spec.ts": `import { test } from "./fixtures/test";\ntest("x", async ({ page }) => {\n  ${ANCHORED}\n});\n` });
  try {
    const r = run(e2e);
    assert.equal(r.status, 0, r.stderr);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("变异：host 通配 [^/]+ → 1（#3513 真实误伤形态）", () => {
  const { dir, e2e } = sandbox({ "bad.spec.ts": `import { test } from "./fixtures/test";\ntest("x", async ({ page }) => {\n  ${WILDCARD}\n});\n` });
  try {
    const r = run(e2e);
    assert.equal(r.status, 1, r.stdout);
    assert.match(r.stderr, /host 通配/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("变异：裸 **/api/** catch-all → 1", () => {
  const { dir, e2e } = sandbox({ "bad2.spec.ts": `import { test } from "./fixtures/test";\ntest("x", async ({ page }) => {\n  ${BARE_GLOB}\n});\n` });
  try {
    const r = run(e2e);
    assert.equal(r.status, 1, r.stdout);
    assert.match(r.stderr, /catch-all/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("失败态：扫不到 .ts → 2", () => {
  const { dir, e2e } = sandbox({});
  try {
    const r = run(e2e);
    assert.equal(r.status, 2, r.stdout);
    assert.match(r.stderr, /结论不可信/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("灵敏度：带具体路径的 **/api/xxx/** glob 不误伤 → 0", () => {
  const { dir, e2e } = sandbox({ "narrow.spec.ts": `import { test } from "./fixtures/test";\ntest("x", async ({ page }) => {\n  ${NARROW_GLOB}\n});\n` });
  try {
    const r = run(e2e);
    assert.equal(r.status, 0, r.stderr);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("灵敏度：整行注释里引用反例不误伤 → 0", () => {
  // 文档必须能写「别这么写：/^https?:\/\/[^/]+\/api\//」而自己不被拦，
  // 否则守卫会逼着把注释改成看不见反例的样子，下一个人就会照抄宽正则。
  const body = `import { test } from "./fixtures/test";\n/**\n * 别这么写：${WILDCARD.trim()}\n * ⚠️ 要用 support/api-route 的 API_ROUTE\n */\n${ANCHORED}\n`;
  const { dir, e2e } = sandbox({ "doc.spec.ts": body });
  try {
    const r = run(e2e);
    assert.equal(r.status, 0, r.stderr);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("灵敏度：new RegExp(API_ROUTE.source + …) 拼接写法不误伤 → 0", () => {
  const { dir, e2e } = sandbox({
    "concat.spec.ts": `import { test } from "./fixtures/test";\ntest("x", async ({ page }) => {\n  await page.route(new RegExp(API_ROUTE.source + "ledgers/(\\\\?.*)?$"), r => r.fulfill({ json: {} }));\n});\n`,
  });
  try {
    const r = run(e2e);
    assert.equal(r.status, 0, r.stderr);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
