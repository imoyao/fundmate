/**
 * `scripts/guard_e2e_pageerror_fixture.mjs` 的回归网（node:test）。
 *
 * 守卫的价值全在「接线断了会红」。本网钉四件事：
 *   1. 干净沙箱（spec 从夹具导入 + 夹具接线齐全）→ 0；
 *   2. 变异：某个 spec 改回从 `@playwright/test` 值导入 `test` → 1；
 *   3. 变异：夹具被掏空（删 auto / 删 pageerror 监听 / 删收尾断言）→ 1；
 *   4. 失败态：扫不到 spec、夹具不存在 → 2（结论不可信不得判绿）。
 *
 * 另有一条灵敏度测试：纯 `import type { Page }` 与内联类型标注不应被误伤——
 * 这两类写法在 86 个 spec 里真实存在，误伤会让守卫天天红、最终被关掉。
 *
 * CI：由 scripts_test job 的 `node --test "scripts/tests/*.test.js"` 自动收。
 */

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { mkdtempSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");

const root = join(__dirname, "..", "..");
const script = join(root, "scripts", "guard_e2e_pageerror_fixture.mjs");

const GOOD_FIXTURE = `
import { expect, test as base } from "@playwright/test";
export { expect };
export const test = base.extend({
  pageErrorGuard: [
    async ({ page }, use) => {
      const errors = [];
      page.on("pageerror", e => errors.push(e.message));
      await use();
      expect(errors).toEqual([]);
    },
    { auto: true }
  ]
});
`;
const GOOD_SPEC = 'import { expect, test, type Page } from "./fixtures/test";\n';

function run(env) {
  const childEnv = { ...process.env };
  delete childEnv.E2E_GUARD_SPEC_DIR;
  delete childEnv.E2E_GUARD_FIXTURE;
  Object.assign(childEnv, env);
  return spawnSync(process.execPath, [script], {
    cwd: root,
    env: childEnv,
    encoding: "utf8",
    shell: false,
  });
}

function sandbox(specs, fixture) {
  const dir = mkdtempSync(join(tmpdir(), "e2e-guard-"));
  const fixtures = join(dir, "fixtures");
  require("node:fs").mkdirSync(fixtures, { recursive: true });
  for (const [name, source] of Object.entries(specs)) writeFileSync(join(dir, name), source);
  if (fixture !== null) writeFileSync(join(fixtures, "test.ts"), fixture);
  return {
    dir,
    env: { E2E_GUARD_SPEC_DIR: dir, E2E_GUARD_FIXTURE: join(fixtures, "test.ts") },
  };
}

test("干净沙箱：spec 走夹具 + 夹具接线齐全 → 0", () => {
  const box = sandbox({ "a.spec.ts": GOOD_SPEC }, GOOD_FIXTURE);
  try {
    const r = run(box.env);
    assert.equal(r.status, 0, `stderr: ${r.stderr}`);
    assert.match(r.stdout, /1 个 spec/);
  } finally {
    rmSync(box.dir, { recursive: true, force: true });
  }
});

test("变异：spec 改回从 @playwright/test 值导入 test → 1", () => {
  const bad = 'import { expect, test } from "@playwright/test";\n';
  const box = sandbox({ "a.spec.ts": GOOD_SPEC, "b.spec.ts": bad }, GOOD_FIXTURE);
  try {
    const r = run(box.env);
    assert.equal(r.status, 1, `stderr: ${r.stderr}`);
    assert.match(r.stderr, /b\.spec\.ts.*绕过公共夹具/);
  } finally {
    rmSync(box.dir, { recursive: true, force: true });
  }
});

test("纯 type 导入与内联类型标注不误伤 → 0", () => {
  const spec = [
    'import { expect, test, type Page } from "./fixtures/test";',
    'import type { BrowserContext } from "@playwright/test";',
    "const page: import(\"@playwright/test\").Page = {} as any;",
    "test('x', () => {});",
  ].join("\n");
  const box = sandbox({ "a.spec.ts": spec }, GOOD_FIXTURE);
  try {
    assert.equal(run(box.env).status, 0);
  } finally {
    rmSync(box.dir, { recursive: true, force: true });
  }
});

for (const [name, broken] of [
  ["删 auto", GOOD_FIXTURE.replace("{ auto: true }", "{}")],
  ["删 pageerror 监听", GOOD_FIXTURE.replace('page.on("pageerror", e => errors.push(e.message));', "")],
  ["删收尾断言", GOOD_FIXTURE.replace("expect(errors).toEqual([]);", "")],
]) {
  test(`变异：夹具被掏空（${name}）→ 1`, () => {
    const box = sandbox({ "a.spec.ts": GOOD_SPEC }, broken);
    try {
      const r = run(box.env);
      assert.equal(r.status, 1, `${name}: stderr ${r.stderr}`);
      assert.match(r.stderr, /缺少/);
    } finally {
      rmSync(box.dir, { recursive: true, force: true });
    }
  });
}

test("失败态：扫不到 spec → 2（结论不可信）", () => {
  const box = sandbox({ "notes.md": "no specs here" }, GOOD_FIXTURE);
  try {
    const r = run(box.env);
    assert.equal(r.status, 2, `stderr: ${r.stderr}`);
  } finally {
    rmSync(box.dir, { recursive: true, force: true });
  }
});

test("失败态：夹具文件不存在 → 2", () => {
  const box = sandbox({ "a.spec.ts": GOOD_SPEC }, null);
  try {
    const r = run(box.env);
    assert.equal(r.status, 2, `stderr: ${r.stderr}`);
  } finally {
    rmSync(box.dir, { recursive: true, force: true });
  }
});

test("真实仓库：全部 spec 走夹具（防接线回潮）", () => {
  const r = run({});
  assert.equal(r.status, 0, `stderr: ${r.stderr}`);
  assert.match(r.stdout, /OK/);
});
