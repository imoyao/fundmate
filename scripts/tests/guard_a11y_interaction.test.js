/**
 * guard_a11y_interaction 回归样本（#1842）。
 *
 * 三组样本各司其职，缺一不可：
 *   · **命中样本** —— 规则真能抓到问题（改宽了要红）；
 *   · **放行样本** —— 不得误报（尤其是 @keyframes 的 from、.is-folded 折叠态、
 *     `opacity: 0.5` 的常驻半透明、PascalCase 业务组件，这四类早期版本都误报过）；
 *   · **名单样本** —— element-plus 图标名单不许被清空（清空后规则 1 对裸写图标静默失效）。
 *
 * 样本取自实际代码里出现过的形态，不是构造的理想化片段。
 *
 * ## 解释器探测与「静默绿」（#119）
 *
 * 本文件原先写死 `process.env.PYTHON || "python"`，而 `python` 这个命令**不是处处都有**
 * （Debian/Ubuntu 只有 `python3`，本仓 CNB 工作区、WSL、多数容器皆如此）。此时
 * `execFileSync` 抛 ENOENT，而 `guard()` 把异常 `toString()` 成 `"spawnSync python ENOENT"`
 * ——里面没有 `aria-label` 也没有 `发现 N 处`，于是「必须命中」的断言全部失败、
 * 「必须放行」的断言**全部假通过**。一次假绿会连带放过之后所有回退。
 *
 * 与 `health_scan_rules.test.js` 同构：先探测真实解释器；探测不到就**显式失败**，
 * 绝不静默跳过。「解释器不在」与「判据没命中」是两件事，必须报出前者。
 */
import { spawnSync } from "node:child_process";
import { pythonOrFail } from "./_python-interpreter.mjs";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import assert from "node:assert/strict";
import test from "node:test";

const SCRIPT = join(process.cwd(), "scripts", "guard_a11y_interaction.py");

// 解释器探测只此一份（`_python-interpreter.mjs`，源 #119）：本文件原先复制了一份
// `findPython()`，改一处修不齐一处。探测不到就**在模块加载期抛错**，绝不静默跳过——
// 「解释器不在」与「判据没命中」是两件事，必须报出前者。
const PY = pythonOrFail();
const PY_BIN = PY[0];
const PY_ARGS = PY.slice(1);

function guard(files) {
  const dir = mkdtempSync(join(tmpdir(), "a11y-guard-"));
  const paths = files.map((content, i) => {
    const p = join(dir, `s${i}.vue`);
    writeFileSync(p, content, "utf8");
    return p;
  });
  const r = spawnSync(PY_BIN, [...PY_ARGS, SCRIPT, ...paths], { encoding: "utf8" });
  // 解释器 / 脚本层面的失败必须直接抛：把 e.stdout 当守卫输出喂给正则，会让
  // 「守卫没跑起来」伪装成「守卫通过」——正是 #119 那 18 个假绿的成因。
  // （退出码 1 是守卫「发现了问题」的正常信号，只有 >1 才是自身崩溃。）
  if (r.error) {
    throw new Error(`守卫脚本无法启动（${PY_BIN}）：${r.error.message}`);
  }
  if (r.status > 1) {
    throw new Error(`守卫脚本异常退出（status=${r.status}）：\n${r.stdout || ""}\n${r.stderr || ""}`);
  }
  return (r.stdout || "") + (r.stderr || "");
}

function load() {
  const r = spawnSync(
    PY_BIN,
    [
      ...PY_ARGS,
      "-c",
      `import importlib.util,sys
spec = importlib.util.spec_from_file_location("g", r"${SCRIPT}")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
print(len(m.EP_ICON_NAMES))`
    ],
    { encoding: "utf8" }
  );
  if (r.status !== 0) {
    throw new Error(`无法导入守卫脚本取图标名单（status=${r.status}）：\n${r.stderr || ""}`);
  }
  return r.stdout.trim();
}

/* ---------- 规则 1：纯图标按钮无可访问名称 ---------- */

test("纯图标按钮缺 aria-label → 命中", () => {
  const out = guard([
    `<template><el-button class="x"><IconifyIconOffline icon="ep:refresh" /></el-button></template>`
  ]);
  assert.match(out, /aria-label\/title/);
});

test("纯图标按钮加了 aria-label → 放行", () => {
  const out = guard([
    `<template><el-button aria-label="刷新"><IconifyIconOffline icon="ep:refresh" /></el-button></template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("图标 + 文字的按钮有可访问名称 → 放行（不得误报）", () => {
  const out = guard([
    `<template><el-button><IconifyIconOffline icon="ep:lightning" />{{ text }}</el-button></template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("element-plus 图标直用（裸 <Plus />）→ 命中", () => {
  const out = guard([`<template><el-button class="x"><Plus /></el-button></template>`]);
  assert.match(out, /aria-label\/title/);
});

test("el-icon 容器包裹 element-plus 图标 → 命中", () => {
  const out = guard([`<template><el-button class="x"><el-icon><Refresh /></el-icon></el-button></template>`]);
  assert.match(out, /aria-label\/title/);
});

test("图标 + 紧跟标签的可见文字 → 放行（早期误报源，报了会加多余 aria-label 覆盖可见文字）", () => {
  const out = guard([
    `<template><el-button size="small" text bg @click="openEdit(tag)"><el-icon class="mr-1"><Edit /></el-icon>编辑</el-button></template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("按钮内文字被 HTML 注释分隔，仍算有可见文字 → 放行", () => {
  const out = guard([
    `<template><el-button><el-icon><Delete /></el-icon><!-- 分隔 -->删除</el-button></template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("PascalCase 业务组件不是图标 → 放行（不得误报）", () => {
  const out = guard([`<template><el-button class="x"><TransactionTable /></el-button></template>`]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("element-plus 图标名单非空且含常用图标（防名单被清空后静默失效）", () => {
  const n = Number(load());
  assert.ok(n > 250, `图标名单只剩 ${n} 个，规则 1 会静默失效`);
});

/* ---------- 规则 2：@click 落在非交互元素 ---------- */

test("div @click 缺 role/tabindex/@keydown → 命中", () => {
  const out = guard([`<template><div class="card" @click="go">x</div></template>`]);
  assert.match(out, /role \/ tabindex \/ @keydown/);
});

test("div @click 三件套齐全 → 放行", () => {
  const out = guard([
    `<template><div role="button" tabindex="0" @click="go" @keydown.enter="go">x</div></template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("有 role+tabindex 但无键盘激活 → 仍命中（半吊子状态）", () => {
  const out = guard([
    `<template><div role="button" tabindex="0" @click="go">x</div></template>`
  ]);
  assert.match(out, /role \/ tabindex \/ @keydown/);
});

test("@click.stop 无表达式的空防护（只 stopPropagation）→ 放行（早期误报源）", () => {
  // 标签必须是 div/span/li —— 守卫只覆盖这三类，用 <footer> 会绕开判据、样本反证不了任何东西
  const out = guard([`<template><div class="road-form" @click.stop>操作区</div></template>`]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("@click 带表达式仍是可点击 → 命中（防「空防护修复」顺手把真命中也放过）", () => {
  const out = guard([`<template><div class="row" @click="pick(row)">行</div></template>`]);
  assert.match(out, /role \/ tabindex \/ @keydown/);
});

test("a11y-allow 写在标签**上方**（自然写法）→ 豁免（早期只向后看窗口，3 处豁免全落空）", () => {
  const out = guard([
    `<template>\n  <!-- a11y-allow 容器内含 el-checkbox -->\n  <div class="row" @click="pick(row)">行</div>\n</template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("@keyup.enter 也是键盘激活 → 放行（补 @keydown 会造成回车双触发）", () => {
  const out = guard([
    `<template><div role="button" tabindex="0" @click="go" @keyup.enter="go">触发</div></template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

/* ---------- 规则四：图标类组件上的 @click（#1866） ---------- */

test("IconifyIconOffline @click 缺键盘等价物 → 命中", () => {
  const out = guard([
    `<template><IconifyIconOffline icon="ep:close" @click="close" /></template>`
  ]);
  assert.match(out, /图标组件需自带/);
});

test("IconifyIconOffline @click + 三件套齐 → 放行", () => {
  const out = guard([
    `<template><IconifyIconOffline icon="ep:close" role="button" tabindex="0" aria-label="关闭" @keydown.enter="close" @click="close" /></template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("element-plus 图标组件裸用 @click → 命中", () => {
  const out = guard([`<template><Plus @click="add" /></template>`]);
  assert.match(out, /图标组件需自带/);
});

test("负样本：组件间自定义事件 @click → 放行（父组件监听子组件 emit，非可点击元素）", () => {
  const out = guard([
    `<template><SearchHistory :options="opts" @click="handleEnter" @delete="handleDelete" /></template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("负样本：组件内部已自带键盘处理的 @click → 放行（TemperatureGaugeCard 根元素写死三件套）", () => {
  const out = guard([
    `<template><TemperatureGaugeCard clickable size="lg" @click="emit('go-detail')" /></template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("图标组件 a11y-allow 豁免 → 放行", () => {
  const out = guard([
    `<template>\n  <!-- a11y-allow 纯装饰图标，父级 span 已承担点击 -->\n  <IconifyIconOffline icon="ep:star" @click="pick" />\n</template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("同行 a11y-allow 豁免 → 放行", () => {
  const out = guard([
    `<template><div class="c" @click="go" a11y-allow><!-- 装饰性容器，交互在子按钮上 --></div></template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

/* ---------- 规则 3：hover 显隐缺兜底（判据最容易被改宽的一类） ---------- */

const HOVER_ONLY = `<template><div class="row"><span class="act">操作</span></div></template>
<style scoped>
.row:hover .act { opacity: 1; }
.act { opacity: 0; }
</style>`;

test("基态隐藏 + 只靠 :hover 显现 + 无兜底 → 命中", () => {
  const out = guard([HOVER_ONLY]);
  assert.match(out, /靠 :hover 才显现/);
});

test("hover 显隐 + :focus-within 兜底 → 放行", () => {
  const out = guard([
    `<template><div class="row"><span class="act">操作</span></div></template>
     <style scoped>
     .row:hover .act, .row:focus-within .act { opacity: 1; }
     .act { opacity: 0; }
     </style>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("hover 显隐 + @media (hover: none) 静态可见兜底 → 放行", () => {
  const out = guard([
    `<template><div class="row"><span class="act">操作</span></div></template>
     <style scoped>
     .row:hover .act { opacity: 1; }
     .act { opacity: 0; }
     @media (hover: none) { .act { opacity: 1; } }
     </style>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("@keyframes 的 from { opacity: 0 } 是动画起点 → 放行（早期误报源）", () => {
  const out = guard([
    `<template><div class="c">x</div></template>
     <style scoped>
     @keyframes fade-up { from { opacity: 0; transform: translateY(24px); } to { opacity: 1; } }
     </style>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test(".is-folded 折叠态 opacity:0 不是 hover 显隐 → 放行（早期误报源）", () => {
  const out = guard([
    `<template><div class="panel is-folded">x</div></template>
     <style scoped>
     .panel.is-folded { opacity: 0; grid-template-rows: 0fr; }
     </style>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("基态 opacity:0.5 常驻半透明 + hover 提亮 → 放行（本来就看得见，早期误报源）", () => {
  const out = guard([
    `<template><button class="grab" tabindex="0">抓</button></template>
     <style scoped>
     .grab { opacity: 0.5; }
     .row:hover .grab, .grab:hover { opacity: 1; }
     </style>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("同类两个元素只有一个补了兜底 → 只报没兜底的那个（类级粒度，非文件级）", () => {
  const out = guard([
    `<template><div class="row"><span class="a">A</span><span class="b">B</span></div></template>
     <style scoped>
     .row:hover .a, .row:focus-within .a { opacity: 1; }
     .row:hover .b { opacity: 1; }
     .a, .b { opacity: 0; }
     </style>`
  ]);
  assert.match(out, /\.row:hover \.b/);
  assert.doesNotMatch(out, /\.row:hover \.a/);
});

/* ---------- 规则 5：口径 tooltip 必须认 focus（#1869 评审 P2） ----------
 *
 * EP 2.14 的 `trigger` 默认值是 `'hover'`，`onFocus` 由 `whenTrigger(trigger,
 * "focus", onOpen)` 条件挂载 ⇒ 不含 `focus` 就根本不注册焦点处理。
 * 于是「`tabindex="0"` 让口径可聚焦」这句话是假的：Tab 到它什么也弹不出来，
 * 比不可聚焦更糟（焦点落在空处）。首版四枚问号全是这样，鼠标走查 100% 通过。
 *
 * 两个变异探针（缺一不可）：
 *   · 判据里没有这条规则 → 命中样本会静默绿（回归网失效）；
 *   · 用 `[^>]*>` 取开标签 → 属性值里带 `>`（`v-if="x > 0"`）时 attrs 被截断，
 *     已修好的代码会**反向误报**（实测踩过，见 _open_tag_end 的注释）。
 */
test("el-tooltip 内有 tabindex 元素但 trigger 不含 focus → 命中", () => {
  const out = guard([
    `<template>
       <el-tooltip content="口径" placement="top">
         <span class="tip" tabindex="0">?</span>
       </el-tooltip>
     </template>`
  ]);
  assert.match(out, /el-tooltip 内有可聚焦元素（tabindex）/);
});

test("el-tooltip 显式 trigger 含 focus → 放行（数组与字符串两种写法都认）", () => {
  const out = guard([
    `<template>
       <el-tooltip content="口径" placement="top" :trigger="['hover', 'focus']">
         <span class="tip" tabindex="0">?</span>
       </el-tooltip>
     </template>`,
    `<template>
       <el-tooltip content="口径" placement="top" trigger="hover focus">
         <span class="tip" tabindex="0">?</span>
       </el-tooltip>
     </template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("el-tooltip 里没有可聚焦元素（纯 hover 提示）→ 放行（不在本条判据范围）", () => {
  const out = guard([
    `<template>
       <el-tooltip content="截断的完整文本" placement="top">
         <span class="ellipsis">很长很长的一段文字</span>
       </el-tooltip>
     </template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("开标签属性值里带 `>`（v-if=\"x > 0\"）→ 仍能取到后面的 trigger（防反向假阳性）", () => {
  // 实测踩过：`[^>]*>` 会在 `v-if="excludedDistorted > 0"` 的 `>` 处截断，
  // 于是 attrs 只到 `v-if="excludedDistorted `，已写好的 `:trigger` 读不到 ⇒
  // **已修复的代码反被判红**（方向反了的假阳性，比漏报更消耗信任）。
  const out = guard([
    `<template>
       <el-tooltip value="x" v-if="excludedDistorted > 0" placement="top"
         :content="excludedTip" :trigger="['hover', 'focus']">
         <span class="excluded-tip" role="img" tabindex="0">被剔除</span>
       </el-tooltip>
     </template>`
  ]);
  assert.doesNotMatch(out, /发现 \d+ 处/);
});

test("负样本：tooltip 在另一个文件里的写法不影响本文件判定（逐文件独立）", () => {
  const out = guard([
    `<template><el-tooltip content="a"><span tabindex="0">?</span></el-tooltip></template>`,
    `<template><el-tooltip content="b" :trigger="['hover', 'focus']"><span tabindex="0">?</span></el-tooltip></template>`
  ]);
  // 只报缺 focus 的那个文件（s0），不连坐 s1
  assert.match(out, /s0\.vue/);
  assert.doesNotMatch(out, /s1\.vue/);
});
