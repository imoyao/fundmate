/**
 * `scripts/guard_nested_dialog_teleport.py` 的回归网。
 *
 * ## WHY 有这份文件
 *
 * 抽屉为了让二级弹窗「只剩一层遮罩」，给 `.recon-detail__body` 挂
 * `.recon-detail--dimmed`（`opacity: .3`）。`opacity` **不是继承属性但沿祖先链相乘**，
 * 于是留在容器里的 `<el-dialog>` 会**连同自己的遮罩**被合成到 30%：面板半透明，
 * 底下的队列与抽屉文字透上来（2026-12-02 用户截图）。
 *
 * 守卫绿 ≠ 守卫有效：本文件用**临时目录夹具**（不依赖被并行 lane 改动的真实文件）逐条
 * 断言「缺属性真转红 / 合法形态不误伤 / 页面层弹窗不误报」，并带两条兜底探针
 * （抽屉组件缺失、闭包内零弹窗）——同 CNB #171 的家规：判据必须有失败态。
 *
 * ## 为什么夹具是「抽屉 → 面板 → 弹窗」三件套
 *
 * 真实形态就是两跳（`ReconQueueDetail` → `ReconStagePanel` / `DomainEDividendTaxTable`
 * → 弹窗）。夹具只放一层会让「只扫直接子组件」的实现也全绿，正好漏掉最常见的写法。
 *
 * ## 不做什么
 *
 * 不解析 SFC AST、不跑前端构建：守卫本身是行级正则 + 引号感知的标签边界，用例按同样
 * 粒度喂样本即可；「真实 DOM 是否真的在抽屉里」由 e2e 的祖先链断言承担。
 */

import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { spawnSync } from "node:child_process";
import { pythonOrFail } from "./_python-interpreter.mjs";

const ROOT = process.cwd();
const GUARD = join(ROOT, "scripts", "guard_nested_dialog_teleport.py");

// 解释器探测只此一份（`_python-interpreter.mjs`）：解释器缺席时「必须放行」的断言
// 会因「什么都没跑」而全部假通过，故加载期即抛错。
const PY = pythonOrFail();
const PY_BIN = PY[0];
const PY_ARGS = PY.slice(1);

/** 造临时沙箱并写入夹具；返回目录路径，结束时由调用方清理。 */
function sandbox(files) {
  const dir = mkdtempSync(join(tmpdir(), "nested-dialog-guard-"));
  for (const [rel, content] of Object.entries(files)) {
    const p = join(dir, rel);
    mkdirSync(join(p, ".."), { recursive: true });
    writeFileSync(p, content, "utf8");
  }
  return dir;
}

/** 在沙箱上跑守卫（GUARD_DIALOG_SRC 指向沙箱），返回 spawnSync 结果。 */
function runGuard(dir) {
  return spawnSync(PY_BIN, [...PY_ARGS, GUARD], {
    cwd: ROOT,
    encoding: "utf8",
    env: { ...process.env, GUARD_DIALOG_SRC: dir },
    // shell 必须为 false：Windows 下交给 cmd 解析会静默吃掉参数（历史坑）
    shell: false
  });
}

function withSandbox(files, fn) {
  const dir = sandbox(files);
  try {
    return fn(runGuard(dir), dir);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

/** 一个弹窗 SFC；`attrs` 插在开标签里（`<el-dialog` 之后、`@update` 之前）。 */
function dialog(attrs = [], extraLines = []) {
  return [
    "<template>",
    "  <el-dialog",
    '    :model-value="modelValue"',
    '    title="补记这笔分红的扣税"',
    '    width="520px"',
    ...attrs,
    '    @update:model-value="close"',
    "  >",
    ...extraLines,
    "    <p>ok</p>",
    "  </el-dialog>",
    "</template>",
    '<script setup lang="ts">',
    "defineProps<{ modelValue: boolean }>();",
    "</script>"
  ].join("\n");
}

/** 抽屉（起点）→ 中间面板 → 弹窗：两跳可达。 */
function drawerFixture(dialogContent) {
  return {
    "components/ReconQueueDetail.vue": [
      "<template>",
      "  <el-drawer append-to-body>",
      "    <ReconStagePanel />",
      "  </el-drawer>",
      "</template>",
      '<script setup lang="ts">',
      'import ReconStagePanel from "./ReconStagePanel.vue";',
      "</script>"
    ].join("\n"),
    "components/ReconStagePanel.vue": [
      "<template>",
      "  <div><RecordTaxDialog /></div>",
      "</template>",
      '<script setup lang="ts">',
      'import RecordTaxDialog from "./RecordTaxDialog.vue";',
      "</script>"
    ].join("\n"),
    "components/RecordTaxDialog.vue": dialogContent
  };
}

test("抽屉内弹窗缺 append-to-body 必红，且报 file:line（守门有效）", () => {
  withSandbox(drawerFixture(dialog()), r => {
    assert.equal(r.status, 1, `缺属性应当判红，实际：${r.stdout}${r.stderr}`);
    assert.match(r.stdout, /RecordTaxDialog\.vue:2:/, "报红必须带 file:line，否则定位靠猜");
    assert.match(r.stdout, /append-to-body/, "报错要点名缺的属性");
  });
});

test("append-to-body 写在开标签后续行也认（多行标签不许只看首行）", () => {
  withSandbox(drawerFixture(dialog(["    append-to-body"])), r => {
    assert.equal(r.status, 0, `属性在后续行被误判成缺属性，实际：${r.stdout}${r.stderr}`);
  });
});

test("属性值里的 `>` 不算标签闭合（引号感知）", () => {
  // 只看首个 `>` 的实现会在这里截断，把后面的 append-to-body 判成不存在。
  withSandbox(
    drawerFixture(dialog(['    :close-on-click-modal="n > 0"', "    append-to-body"])),
    r => {
      assert.equal(r.status, 0, `引号内的 > 被当成闭合，实际：${r.stdout}${r.stderr}`);
    }
  );
});

test(':append-to-body="false" 不算合规（显式留在容器里正是要拦的形态）', () => {
  withSandbox(drawerFixture(dialog(['    :append-to-body="false"'])), r => {
    assert.equal(r.status, 1, `绑定成 false 应当判红，实际：${r.stdout}${r.stderr}`);
    assert.match(r.stdout, /RecordTaxDialog\.vue:2:/);
  });
});

test('v-bind:append-to-body="true" 放行（同一 prop 的长写法）', () => {
  withSandbox(drawerFixture(dialog(['    v-bind:append-to-body="true"'])), r => {
    assert.equal(r.status, 0, `长写法被误判，实际：${r.stdout}${r.stderr}`);
  });
});

test("页面层弹窗不判，但覆盖面要打印（不误报也不静默漏判）", () => {
  const files = drawerFixture(dialog(["    append-to-body"]));
  // index.vue 在页面层渲染 ReconBatchDialog：它不在抽屉闭包里，缺属性是合法形态。
  files["index.vue"] = [
    "<template>",
    "  <div>",
    "    <ReconQueueDetail />",
    "    <ReconBatchDialog />",
    "  </div>",
    "</template>",
    '<script setup lang="ts">',
    'import ReconQueueDetail from "./components/ReconQueueDetail.vue";',
    'import ReconBatchDialog from "./components/ReconBatchDialog.vue";',
    "</script>"
  ].join("\n");
  files["components/ReconBatchDialog.vue"] = dialog();
  withSandbox(files, r => {
    assert.equal(r.status, 0, `页面层弹窗被误伤，实际：${r.stdout}${r.stderr}`);
    assert.match(r.stdout, /页面层弹窗 1 个/, "跳过清单必须打印，否则「漏判」与「不判」长得一样");
    assert.match(r.stdout, /ReconBatchDialog\.vue/, "跳过清单要能点名文件");
  });
});

test("注释里的反例与 script 段里的字符串不误伤", () => {
  const noisy = dialog(
    ["    append-to-body"],
    [
      '    <!-- 反例（不许这么写）：<el-dialog width="520px"> 留在抽屉里 -->',
      "    <p>ok</p>"
    ]
  ).replace(
    "defineProps<{ modelValue: boolean }>();",
    'defineProps<{ modelValue: boolean }>();\nconst sample = "<el-dialog>";'
  );
  withSandbox(drawerFixture(noisy), r => {
    assert.equal(r.status, 0, `注释 / script 里的样例被误伤，实际：${r.stdout}${r.stderr}`);
  });
});

test("dialog-append-allow 只放行它自己那一个弹窗，且台账可见", () => {
  // 同一个文件里两个弹窗：第一个带标记（有理由的例外），第二个必须照样判红。
  const twoDialogs = [
    "<template>",
    "  <!-- dialog-append-allow: 该浮层设计上就是抽屉内的局部定位层 -->",
    "  <el-dialog",
    '    :model-value="modelValue"',
    '    title="第一个"',
    "  />",
    "  <el-dialog",
    '    :model-value="modelValue"',
    '    title="第二个"',
    "  />",
    "</template>"
  ].join("\n");
  withSandbox(drawerFixture(twoDialogs), r => {
    assert.equal(r.status, 1, `第二个弹窗应当仍判红，实际：${r.stdout}${r.stderr}`);
    assert.match(r.stdout, /RecordTaxDialog\.vue:7:/, "报红应指向第二个弹窗（第 7 行）");
    assert.match(r.stdout, /放行 1 个/, "豁免台账必须可见（不许悄悄堆积）");
  });
});

test("兜底：抽屉组件不在 ⇒ exit 2（闭包起点丢了，结论不可信）", () => {
  withSandbox({ "components/RecordTaxDialog.vue": dialog() }, r => {
    assert.equal(r.status, 2, `起点缺失应退 2，实际：${r.stdout}${r.stderr}`);
    assert.match(r.stdout, /找不到抽屉组件/);
  });
});

test("兜底：抽屉闭包内零弹窗 ⇒ exit 2（零命中不是合规）", () => {
  const files = drawerFixture(dialog(["    append-to-body"]));
  // 把面板里的弹窗拿掉：闭包还在，但一个 <el-dialog> 都没有 —— 只可能是渲染方式变了。
  files["components/ReconStagePanel.vue"] = [
    "<template>",
    "  <div>没有弹窗</div>",
    "</template>"
  ].join("\n");
  withSandbox(files, r => {
    assert.equal(r.status, 2, `零命中应退 2，实际：${r.stdout}${r.stderr}`);
    assert.match(r.stdout, /扫不到任何 <el-dialog>/);
  });
});

test("兜底：空目录 ⇒ exit 2（不得退化成零命中 = 通过）", () => {
  withSandbox({}, r => {
    assert.equal(r.status, 2, `空目录应退 2，实际：${r.stdout}${r.stderr}`);
    assert.match(r.stdout, /扫不到任何 \.vue/);
  });
});

test("真实仓库探针：本仓对账工作台的抽屉内弹窗全部挂到 body", () => {
  // 不用 GUARD_DIALOG_SRC，直接扫仓库：夹具全绿而真实文件漏了，等于守卫没守到点上。
  const r = spawnSync(PY_BIN, [...PY_ARGS, GUARD], { cwd: ROOT, encoding: "utf8", shell: false });
  assert.equal(r.status, 0, `真实仓库判红：${r.stdout}${r.stderr}`);
  assert.match(r.stdout, /全部挂到 body/, "成功路径要自报扫了几个弹窗");
});
