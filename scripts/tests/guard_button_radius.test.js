/**
 * guard_button_radius 回归网（2026-12-25 全站按钮统一胶囊、取消对账中心例外）。
 *
 * 三组样本缺一不可：
 *   · 命中样本 —— 修复前的真实 reconButtons.scss 局部覆写、按钮自造 6px / --radius-xs、
 *     页面级重定义 --el-border-radius-base，全部必须转红；
 *   · 放行样本 —— 消费统一令牌 --radius-button、非按钮圆角、带理由的行内豁免，不得误报；
 *   · 元样本 —— 报错行号必须指到出问题的声明行；真实文件零命中 + 注入回红探针，
 *     证明前者不是「什么都没跑」的假绿。
 */
import { spawnSync } from "node:child_process";
import { pythonOrFail } from "./_python-interpreter.mjs";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import assert from "node:assert/strict";
import test from "node:test";

const ROOT = process.cwd();
const SCRIPT = join(ROOT, "scripts", "guard_button_radius.py");
const REAL_FILE = join(
  ROOT,
  "frontend/src/components/CopyCodeButton/index.vue"
);

const PY = pythonOrFail();
const PY_BIN = PY[0];
const PY_ARGS = PY.slice(1);

function run(paths) {
  const r = spawnSync(PY_BIN, [...PY_ARGS, SCRIPT, ...paths], {
    encoding: "utf8",
  });
  if (r.error) throw r.error;
  if (r.status > 1 || r.status === null) {
    throw new Error(`守卫崩溃 (${r.status}): ${r.stderr}`);
  }
  return { code: r.status, out: r.stdout + r.stderr };
}

const TMP = mkdtempSync(join(tmpdir(), "button-radius-guard-"));
let seq = 0;
function sample(source, name = "sample.vue") {
  const path = join(TMP, `${++seq}-${name}`);
  writeFileSync(path, source, "utf8");
  return path;
}

test("命中：对账中心旧局部覆写 .el-button 圆角", () => {
  const p = sample(
    `<style scoped lang="scss">
.recon-workbench-page,
.recon-detail-drawer {
  .el-button {
    border-radius: var(--radius-pill);
  }
}
</style>
`,
    "reconButtons.scss"
  );
  const r = run([p]);
  assert.equal(r.code, 1, r.out);
  assert.match(r.out, /\[el-override\]/);
  assert.match(r.out, /:5\]/);
});

test("命中：按钮类自造字面量或非统一令牌", () => {
  const p = sample(
    `<style scoped>
.copy-code-btn {
  border-radius: var(--radius-xs);
}
.icon-btn {
  border-radius: 6px;
}
</style>
`
  );
  const r = run([p]);
  assert.equal(r.code, 1, r.out);
  assert.equal((r.out.match(/\[btn-radius\]/g) ?? []).length, 2);
  assert.match(r.out, /:6\].*icon-btn/);
});

test("命中：页面级重定义按钮圆角基座变量", () => {
  const p = sample(
    `<style scoped>
.recon-workbench-page {
  --el-border-radius-base: 4px;
}
</style>
`
  );
  const r = run([p]);
  assert.equal(r.code, 1, r.out);
  assert.match(r.out, /\[base-shadow\]/);
});

test("放行：统一令牌、非按钮元素、带理由豁免", () => {
  const p = sample(
    `<style scoped>
.copy-code-btn {
  border-radius: var(--radius-button);
}
.btn-welcome-cta {
  /* button-radius-allow: 历史 SVG 按钮刻意保持直角 */
  border-radius: 0;
}
.card-block {
  border-radius: 12px;
}
.reason-tag {
  border-radius: var(--radius-pill);
}
</style>
`
  );
  const r = run([p]);
  assert.equal(r.code, 0, r.out);
});

test("不放行：裸豁免标记无理由", () => {
  const p = sample(
    `<style scoped>
.icon-btn {
  /* button-radius-allow */
  border-radius: 4px;
}
</style>
`
  );
  const r = run([p]);
  assert.equal(r.code, 1, r.out);
});

test("SCSS 嵌套：行号指到嵌套子块声明行，父块不误算", () => {
  const p = sample(
    `<style scoped lang="scss">
.wrapper {
  padding: 8px;
  .inline-add-btn {
    border-radius: 9999px;
  }
}
</style>
`,
    "nested.scss"
  );
  const r = run([p]);
  assert.equal(r.code, 1, r.out);
  assert.match(r.out, /\[btn-radius\].*:5\]/);
});

test("豁免不跨块：文件别处的 allow 不误放行当前块", () => {
  const p = sample(
    `<style scoped>
.legacy-btn {
  /* button-radius-allow: 理由 */
  border-radius: 0;
}
.icon-btn {
  border-radius: 6px;
}
</style>
`
  );
  const r = run([p]);
  assert.equal(r.code, 1, r.out);
  assert.equal((r.out.match(/icon-btn/g) ?? []).length, 1);
});

test("真实仓库：零命中；注入 6px 后必须报红并指到第 77 行", () => {
  const clean = run([]);
  assert.equal(clean.code, 0, clean.out);

  const original = readFileSync(REAL_FILE, "utf8");
  assert.ok(original.includes("border-radius: var(--radius-button);"));
  const injected = original.replace(
    "border-radius: var(--radius-button);",
    "border-radius: 6px;"
  );
  const p = sample(injected, "CopyCodeButton.vue");
  const r = run([p]);
  assert.equal(r.code, 1, r.out);
  assert.match(r.out, /\[btn-radius\]/);
  assert.match(r.out, /:77\]/);
});
