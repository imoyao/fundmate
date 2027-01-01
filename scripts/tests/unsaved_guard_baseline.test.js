/**
 * 未保存守卫的基线语义（#1845 回归钉死）。
 *
 * 回归本身只有一行「基线为 null 时不算脏」，但它是**用户可见的骚扰**：
 * 取错基线 → 弹窗没打开就算「有未保存修改」→ 叠上 onBeforeRouteLeave，
 * 用户在账户列表点一张卡片都被问「确定放弃吗？」。
 *
 * 抽成纯函数就是为了能在这里断言 —— composable 本身依赖 vue / vue-router / element-plus，
 * node:test 环境解析不了那条 ESM 依赖链。故这里读源码文本做等价实现，
 * 并用第一条用例把两者钉在一起（实现改了而测试没改，第一条会失败）。
 */
import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

/** 去掉注释再匹配——否则文档里写「旧写法是 ref("")」这类说明会被当成代码（今天已被咬第三次）。 */
function stripComments(text) {
  return text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");
}

const SRC_RAW = readFileSync(
  join(process.cwd(), "frontend", "src", "composables", "useUnsavedChangesGuard.ts"),
  "utf8"
);
const SRC = stripComments(SRC_RAW);

/** 与源码 isFormDirtyJson 保持一致的实现 */
function isFormDirtyJson(baseline, currentJson) {
  if (baseline === null) return false;
  return currentJson !== baseline;
}

test("源码里确实有「基线为 null 视为不脏」这行（防实现与测试漂移）", () => {
  assert.match(SRC, /if \(baseline === null\) return false;/);
  // 旧写法（拿空串当基线）不得复活
  assert.doesNotMatch(SRC, /initialSnapshot = ref\(""\)/);
  // 三个弹窗都必须用共享 helper，不允许各自再写一份快照比较。
  // #1880 起新增 useDialogForm（内部转调 useFormDirty），两者都算「共享 helper」。
  // #980 起 TransactionEditDialog 的表单状态机搬进 useTransactionEditForm.ts，
  // 判据跟着代码走（否则这条守门会因为「文件里不再有那行」而假红）。
  for (const f of [
    "frontend/src/components/TransactionTable/transactionEdit/useTransactionEditForm.ts",
    "frontend/src/views/asset/inventory/components/AssetEditDialog.vue",
    "frontend/src/views/asset/ledgers/components/CreateAccountDialog.vue"
  ]) {
    const t = readFileSync(join(process.cwd(), f), "utf8");
    assert.match(t, /useFormDirty|useDialogForm/, `${f} 应改用 useFormDirty/useDialogForm`);
    assert.doesNotMatch(t, /JSON\.stringify\([^)]*\) !== initialSnapshot/);
  }
});

test("#1880：弹窗关闭侧也必须复位基线（否则「保存后」仍弹未保存修改）", () => {
  // 关闭只有两条路：保存成功、放弃修改——两者都只把 modelValue 置 false。
  // 若 watch / 事件处理器只处理打开分支，表单留着改后的值而基线还是打开时的值，
  // isDirty 仍为 true，叠上 onBeforeRouteLeave 就是「关掉弹窗后点侧边栏仍被拦」。
  const cases = [
    {
      f: "frontend/src/views/asset/inventory/components/AssetEditDialog.vue",
      // 关闭分支不能是早退
      mustNotMatch: /if \(!open\) \{\s*return;/,
      mustMatch: /fillOnOpen\(open/
    },
    {
      f: "frontend/src/views/asset/ledgers/components/CreateAccountDialog.vue",
      mustNotMatch: /if \(val\) \{\s*markClean\(\);?\s*\}\s*\);/,
      mustMatch: /fillOnOpen\(val/
    },
    {
      f: "frontend/src/components/TransactionTable/TransactionEditDialog.vue",
      // 挂 @close（关闭后复位）而不是 before-close（那是「询问是否关闭」）
      mustMatch: /@close="resetAfterClose"/
    }
  ];
  for (const c of cases) {
    const t = readFileSync(join(process.cwd(), c.f), "utf8");
    assert.match(t, c.mustMatch, `${c.f} 应有 ${c.mustMatch}`);
    if (c.mustNotMatch) {
      assert.doesNotMatch(t, c.mustNotMatch, `${c.f} 不应有关闭分支早退`);
    }
  }
});

test("#1880：useDialogForm 打开与关闭两种态都同步基线", () => {
  const guard = readFileSync(
    join(process.cwd(), "frontend/src/composables/useUnsavedChangesGuard.ts"),
    "utf8"
  );
  // 填值与 markClean 必须在同一个函数体内——只做一半会复现 #1845 的变种
  const m = guard.match(/function fillOnOpen[\s\S]*?\n  }/);
  assert.ok(m, "应有 fillOnOpen");
  assert.match(m[0], /form\.value = next;/, "fillOnOpen 应写回表单");
  assert.match(m[0], /markClean\(\)/, "fillOnOpen 应同步基线");
});

test("弹窗未打开（基线 null）→ 不算脏，即使表单初值是对象", () => {
  assert.equal(isFormDirtyJson(null, JSON.stringify({})), false);
  assert.equal(isFormDirtyJson(null, JSON.stringify({ notes: "" })), false);
});

test("打开后未改动 → 不算脏", () => {
  const snap = JSON.stringify({ notes: "x" });
  assert.equal(isFormDirtyJson(snap, JSON.stringify({ notes: "x" })), false);
});

test("打开后有改动 → 算脏", () => {
  const snap = JSON.stringify({ notes: "x" });
  assert.equal(isFormDirtyJson(snap, JSON.stringify({ notes: "y" })), true);
});

test("把 null 误当空串基线就是 #1845 那个 bug（此用例即回归本身）", () => {
  const current = JSON.stringify({});
  assert.equal(isFormDirtyJson(null, current), false); // 正确
  assert.equal("" !== current, true); // 旧实现：永远脏 → 用户什么都没填也被拦
});
/**
 * 成功路径必须清脏基线（#1884 补漏）。
 *
 * ## 为什么要有这条
 *
 * #1883 把三个弹窗的脏基线收口进 `useDialogForm` / `useFormDirty`，但只在 watch 的
 * 「打开」分支同步了基线——**成功路径漏了**。缺这一句的后果不是报错，而是
 * `isDirty` 在操作成功后仍为 true；叠上守卫里的 `onBeforeRouteLeave`（它在 setup 里
 * 无条件注册、不随弹窗开关注销），用户就带着一件「已经做完的事」被问
 * 「确定放弃吗？」。
 *
 * `MigrateDialog` 是同一问题的另一种形态：它的脏状态不是表单快照，而是一个选中的
 * id（`migrateTargetLedgerId !== null`），所以压根不进 `useFormDirty` /
 * `useDialogForm` 那套机制，只能手动复位——也最容易漏。
 */

/**
 * 按花括号配对提取 async 函数体，**不靠缩进猜**。
 *
 * `CreateAccountDialog.handleCreate` 就是反例：函数从 94 行开始，第 98 行的
 * `\n  }` 闭的是 `if (!name.trim())` 而非函数本身——按缩进截断会把 115 行的
 * `markSaved()` 判成「不在函数体内」，得到一个假失败。
 */
function extractAsyncFunctionBody(src, name) {
  const start = src.search(new RegExp(`async function ${name}\\s*\\(`));
  if (start === -1) return null;
  const open = src.indexOf("{", start);
  if (open === -1) return null;
  let depth = 0;
  for (let i = open; i < src.length; i++) {
    if (src[i] === "{") depth++;
    else if (src[i] === "}") {
      depth--;
      if (depth === 0) return src.slice(open, i + 1);
    }
  }
  return null;
}

test("#1884：成功路径内必须复位脏基线（打开时复位不算）", () => {
  const cases = [
    {
      f: "frontend/src/views/asset/inventory/components/AssetEditDialog.vue",
      fn: "save",
      reset: /markSaved\(\)|markClean\(\)/
    },
    {
      f: "frontend/src/views/asset/ledgers/components/CreateAccountDialog.vue",
      fn: "handleCreate",
      reset: /markSaved\(\)|markClean\(\)/
    },
    {
      // #980：handleSave 从 SFC 搬进 useTransactionEditForm.ts，判据跟着代码走
      f: "frontend/src/components/TransactionTable/transactionEdit/useTransactionEditForm.ts",
      fn: "handleSave",
      reset: /markClean\(\)/
    },
    {
      // 非表单型脏状态：复位的是被选中的 id 本身
      f: "frontend/src/views/asset/ledgers/components/MigrateDialog.vue",
      fn: "handleMigrate",
      reset: /migrateTargetLedgerId\.value = null/
    }
  ];

  for (const c of cases) {
    const t = stripComments(readFileSync(join(process.cwd(), c.f), "utf8"));
    const body = extractAsyncFunctionBody(t, c.fn);
    assert.ok(body, `${c.f} 应能提取 async function ${c.fn} 的函数体`);
    assert.match(
      body,
      c.reset,
      `${c.f} 的 ${c.fn}() 成功后必须复位脏基线，否则「保存完离开页面」会被问「确定放弃」`
    );
  }
});

/**
 * 已声明脏基线的快速录入表单，挂载时必须先复位一次。
 *
 * `BuyForm` / `SellForm` 目前是**安全的**——各自声明了 `initialSnapshot` 且挂载即
 * `markFormClean()`，不会复现 #1845 那个「弹窗没打开就算脏」的回归。但这份安全靠
 * 「每个作者都记得写初始化那一行」维持：少写一次就是一个用户可见的拦截。
 *
 * 判据按「已声明脏基线」触发，而不是要求所有表单都接入——未接入的表单不归这条管，
 * 否则这条守门会变成「暗中逼所有表单加守卫」的隐藏规范。
 */

test("已声明脏基线的快速录入表单，挂载时必须先复位一次", () => {
  let checked = 0;
  for (const f of [
    "frontend/src/components/QuickEntry/BuyForm.vue",
    "frontend/src/components/QuickEntry/SellForm.vue",
    "frontend/src/views/asset/investment/manual/DividendForm.vue"
  ]) {
    const t = stripComments(readFileSync(join(process.cwd(), f), "utf8"));
    if (!/initialSnapshot = ref\(|useFormDirty|useDialogForm/.test(t)) continue;
    checked++;
    assert.match(
      t,
      /markFormClean\(\)|markClean\(\)|fillOnOpen\(/,
      `${f} 声明脏基线后必须在挂载时复位一次，否则未打开即判定为「有未保存修改」`
    );
  }
  assert.ok(checked > 0, "至少应检查到一个表单，否则本条守门是空转");
});

/**
 * 页面 + 它 import 的**本地模块**的正文（去注释）。
 *
 * 为什么不止读页面文件（2026-12-07）：脏判定的载体可以从页面搬进 composable
 * （`index.vue` 六个表单 ref + 任一脏 → `manualView/useManualForms.ts`，
 * 页面因此从 492 行压回 396 行）。判据要守的是「页面级的守卫真的读到了每个
 * 表单的 isDirty」，而不是「这几行必须长在某个路径里」——把载体认死会让
 * 合法的抽取动作被判红，逼人为了过守卫把逻辑塞回上帝页面。
 *
 * 但也不能放宽成「全仓搜一遍」：那样一个没人 import 的死文件就能满足判据。
 * 故只认**页面 import 到的本地模块**，且只认一层（越过一层就等于脱离页面）。
 */
function pageAndLocalModules(page) {
  const raw = readFileSync(join(process.cwd(), page), "utf8");
  const texts = [{ file: page, text: stripComments(raw) }];
  for (const m of raw.matchAll(/from\s+["'](\.[^"']+)["']/g)) {
    const base = join(process.cwd(), page, "..", m[1]).replace(/\\/g, "/");
    for (const cand of [base, `${base}.ts`, `${base}.vue`, `${base}/index.ts`]) {
      try {
        texts.push({ file: cand, text: stripComments(readFileSync(cand, "utf8")) });
        break;
      } catch {
        // 不是文件（例如指向目录下别的扩展名）：跳过
      }
    }
  }
  return texts;
}

test("#1891：挂了快速录入表单的页面必须接上未保存守卫", () => {
  const page =
    "frontend/src/views/asset/investment/manual/index.vue";
  const pageText = stripComments(readFileSync(join(process.cwd(), page), "utf8"));
  const modules = pageAndLocalModules(page);
  const t = [pageText, ...modules.filter(m => m.file !== page).map(m => m.text)].join("\n");

  // 页面挂了三个表单（这条只看页面本身：组件标签必须在页面模板里）
  for (const form of ["BuyForm", "SellForm", "DividendForm"]) {
    assert.match(pageText, new RegExp(`<${form}`), `页面应挂载 ${form}`);
  }
  // 守卫必须真的调了，而不是只 import
  assert.match(
    pageText,
    /useUnsavedChangesGuard\s*\(/,
    "页面必须调 useUnsavedChangesGuard，否则填一半切走会静默丢数据"
  );
  // 且脏状态要真的读到了三个表单（只看 isDirty 存在不够）；载体可以在页面或它 import 的模块里
  for (const form of ["buyFormRef", "sellFormRef", "dividendFormRef"]) {
    assert.match(
      t,
      new RegExp(`${form}\\.value\\?\\.isDirty`),
      `守卫应读 ${form}.isDirty`
    );
  }
});

/**
 * 三个快速录入表单都必须 expose isDirty —— 页面级守卫只能通过它读脏状态。
 *
 * 此前 DividendForm 只 expose 了 handleSubmit / resetForm，页面想拦也拦不了。
 */

test("#1891：三个快速录入表单都必须 expose isDirty", () => {
  for (const f of [
    "frontend/src/components/QuickEntry/BuyForm.vue",
    "frontend/src/components/QuickEntry/SellForm.vue",
    "frontend/src/views/asset/investment/manual/DividendForm.vue"
  ]) {
    const t = stripComments(readFileSync(join(process.cwd(), f), "utf8"));
    const m = t.match(/defineExpose\(\{([^}]*)\}\)/);
    assert.ok(m, `${f} 应有 defineExpose`);
    assert.match(m[1], /\bisDirty\b/, `${f} 必须 expose isDirty，否则父组件无法拦路由离开`);
  }
});

/**
 * 切换操作类型也必须问一次（#1891 第二步）。
 *
 * 三个表单靠 v-if / v-else-if 互斥渲染，切 opType 会**直接销毁**已填的那个——
 * 这不是路由离开，onBeforeRouteLeave 拦不住。上一轮只补了页面守卫，
 * 结果「点一下卖出标签想看看怎么填」会丢掉填好的买入表单。
 *
 * 判据盯两件事，缺任一就复发：
 *   1. opType 必须是 computed setter（直接改 ref 绕过守卫）；
 *   2. setter 里必须有异步确认，不能是同步赋值。
 */

test("#1891：切换操作类型前必须确认（v-if 销毁表单，路由守卫拦不住）", () => {
  const page = "frontend/src/views/asset/investment/manual/index.vue";
  const hook = "frontend/src/views/asset/investment/manual/manualView/useOpTypeSwitch.ts";
  const pageText = stripComments(readFileSync(join(process.cwd(), page), "utf8"));
  const t = stripComments(readFileSync(join(process.cwd(), hook), "utf8"));

  // 判据一：页面必须真的用上那份守卫（否则实现躺在 composable 里没人调也能过）
  assert.match(
    pageText,
    /useOpTypeSwitch\s*\(/,
    "页面必须接 useOpTypeSwitch，否则 opType 会退回裸 ref、绕过切换确认"
  );
  assert.match(
    pageText,
    /isFormDirty:\s*\(\)\s*=>\s*isFormDirty\.value/,
    "守卫必须读到页面级脏状态（否则切换永远不确认）"
  );

  // M29/P3 起操作码由后端目录驱动、收成单个 `opCode`（原先证券 / 基金两个
  // `stockOpType` / `fundOpType`）。判据要守的是「它仍是带确认的 computed setter」，
  // 而不是「必须存在两个 ref」——换数据源不该把守卫一起换掉。
  const m = t.match(/const opCode = computed<string \| null>\(\{[\s\S]*?\n\s*\}\);/);
  assert.ok(m, "opCode 应是 computed（setter 才能拦切换），当前是 ref 就会绕过守卫");
  // 注意 `set` 与 `(` 之间还有冒号：对象方法写法是 `set: (v) => {}`
  assert.match(m[0], /set\s*:\s*\(/, "opCode 的 computed 应有 setter");
  assert.match(m[0], /switchOpType|confirmDiscard/, "opCode 的 setter 应先确认再写值");

  // 切换在途锁：没有它，连点会弹多个确认框
  assert.match(t, /switching/, "应有切换在途锁，防止连点弹多个确认框");
});

/**
 * 复用同一份字段组件的弹窗，守卫必须都接上（#1896）。
 *
 * `AccountFormFields`（13 个字段）被三个弹窗复用，而守卫是**逐个文件各写各的**，
 * 于是覆盖不齐：`CreateAccountDialog` 早有了（#1892），`EditAccountDialog` 却没有——
 * 它甚至自己写了一份 `editFormSnapshot` + `JSON.stringify` 比较，但**只用来禁用保存
 * 按钮**，没有任何人读它，于是「改了费率配置点关闭 / ESC / 点遮罩」全程静默丢弃。
 *
 * 这类漏点组件层守门抓不到：出问题的不是字段组件，是**宿主有没有接线**。
 *
 * 第三个宿主 `import/components/CreateLedgerDialog.vue` 同样没有组件级守卫，但**它不需要**：
 * 全部字段都来自 `useImportWizardContext()`（纯展示组件、无自己的 state），数据集中在
 * `useImportWizard`（draft ×34 / persist ×4），且导入页有页面级 `useImportLeaveGuard`
 * 按 `hasUnsavedDraftWork` 拦路由离开与关标签页；关弹窗也不清空数据，再打开还在。
 * 给它再加一道守卫会是**重复拦截**，还可能与向导自身的步骤流转打架。
 * 故本条只覆盖前两个宿主——判断依据是「数据归谁管」，不是「有没有守卫」。
 */
test("#1896：复用 AccountFormFields 的弹窗必须接上未保存守卫", () => {
  for (const f of [
    "frontend/src/views/asset/ledgers/components/CreateAccountDialog.vue",
    "frontend/src/views/asset/ledgers/components/EditAccountDialog.vue"
  ]) {
    const t = stripComments(readFileSync(join(process.cwd(), f), "utf8"));
    // 脏基线必须走共享 helper，不允许各自再写一份 JSON.stringify 比较
    assert.match(
      t,
      /useDialogForm|useFormDirty/,
      `${f} 应改用 useDialogForm/useFormDirty，而不是自己写快照比较`
    );
    assert.doesNotMatch(
      t,
      /JSON\.stringify\([^)]*\)\s*!==\s*\w*[Ss]napshot/,
      `${f} 不应保留手写的快照比较`
    );
    // 守卫必须真的调了（注册 onBeforeRouteLeave），不是只 import
    assert.match(
      t,
      /useUnsavedChangesGuard\s*\(/,
      `${f} 必须调 useUnsavedChangesGuard，否则改完关闭静默丢弃`
    );
    // 成功后必须复位，否则「存完账离开页面」又被问「确定放弃」
    assert.match(t, /markSaved\(\)|markClean\(\)/, `${f} 保存成功后应复位脏基线`);
    // 关闭四路里的前两路必须**真的接上返回值**——只调 useUnsavedChangesGuard
    // 不解构，路由离开会拦而点关闭 / ESC / 点遮罩照样静默丢弃。
    // PR #1898 首版即此形态，当时判据只断言「调了」，跑绿却没修到核心诉求。
    assert.match(
      t,
      /:before-close="onBeforeClose"/,
      `${f} 的 el-dialog 应挂 :before-close，否则关闭按钮 / ESC / 点遮罩静默丢弃`
    );
    assert.match(
      t,
      /requestClose\s*\(/,
      `${f} 的取消按钮应走 requestClose，否则底部取消静默丢弃（程序化 close 走不到 before-close）`
    );
  }
});

/**
 * 资产分布图不许出现「手写 pie option」（#1902）。
 *
 * design.md「Data Visualization」把「禁止硬编码 hex、`--chart-01~08` 循环取色」列为**红线**。
 * 红线靠自觉执行时，有两个执行点就会漂移——有人给某一处单独调了色，下次改规范就漏掉它。
 * 首页资产看板此前就是这么长出第二套的（自己维护了 4 个色值，**超 4 分类时颜色重复**）。
 *
 * 判据只看业务组件（Charts/ 下那个实现本身当然要有 pie option）。
 */
test("#1902：业务组件不得手写 pie option，统一走 AssetAllocationDonut", () => {
  for (const f of [
    "frontend/src/views/welcome/components/WelcomeAssetBoard.vue",
    "frontend/src/views/asset/panorama/components/CategoryBalanceTable.vue",
    "frontend/src/views/asset/ledgers/components/LedgerDetailOverview.vue"
  ]) {
    const t = stripComments(readFileSync(join(process.cwd(), f), "utf8"));
    assert.doesNotMatch(
      t,
      /type: "pie"/,
      `${f} 不应手写 pie option，请用 AssetAllocationDonut（design.md 配色红线只有它一个执行点）`
    );
    assert.doesNotMatch(
      t,
      /chartColors|--chart-01"\s*,\s*$/m,
      `${f} 不应自己维护配色数组，红线要求走 --chart-01~08 循环`
    );
  }
});

/** 按花括号配对提取同步函数体（resetForm 不是 async，async 版找不到它）。 */
function extractFunctionBody(src, name) {
  const start = src.search(new RegExp(`function ${name}\\s*\\(`));
  if (start === -1) return null;
  const open = src.indexOf("{", start);
  if (open === -1) return null;
  let depth = 0;
  for (let i = open; i < src.length; i++) {
    if (src[i] === "{") depth++;
    else if (src[i] === "}") {
      depth--;
      if (depth === 0) return src.slice(open, i + 1);
    }
  }
  return null;
}

/**
 * resetForm 必须「先重置表单、后记脏基线」——顺序反了会造出**用户从未提交过**的拦截。
 *
 * ## 现象（2026-10-17 用户实测）
 *
 * 快速记账抽屉点「确认记账」成功后，弹出「未保存的修改／交易表单已填写，确定放弃吗？」；
 * 点「继续编辑」留下的是一个**已被清空**的表单。
 *
 * ## 根因
 *
 * `BuyForm` / `SellForm` 的 `resetForm()` 把 `markFormClean()` 写在
 * `Object.assign(form, defaultForm())` **之前**：快照记下「本轮刚填的值」，
 * 紧接着表单被重置成默认值 → 基线 ≠ 当前 → `isDirty` 恒为 true。
 * 提交成功后 `TransactionDrawer.onSubmitSuccess` 走 `visible.value = false`
 * （v-model setter 那一路），读到脏就弹框。
 *
 * ## 为什么判据盯「顺序」而不是「有没有 markFormClean」
 *
 * #1884 那条只断言「`resetForm` 里出现过 `markFormClean`」，对本 bug 完全无感，
 * 于是错了一个月没被拦住。同页 `DividendForm` 顺序本就正确（先重置后记快照），
 * 所以只有抽屉入口复现——也就是用户说的「有时候」。
 *
 * 提取函数体靠花括号配对，不按缩进截取（#1891 踩过的坑：`if` 块会被误闭）。
 */
test("resetForm 必须先重置表单再记脏基线（否则提交成功后误弹「未保存的修改」）", () => {
  for (const f of [
    "frontend/src/components/QuickEntry/BuyForm.vue",
    "frontend/src/components/QuickEntry/SellForm.vue",
    "frontend/src/views/asset/investment/manual/DividendForm.vue"
  ]) {
    const t = stripComments(readFileSync(join(process.cwd(), f), "utf8"));
    const body = extractFunctionBody(t, "resetForm");
    assert.ok(body, `${f} 应能提取 function resetForm 的函数体`);
    const resetAt = body.search(/Object\.assign\(\s*form/);
    const markAt = body.search(/markFormClean\(\)/);
    assert.ok(resetAt !== -1, `${f} 的 resetForm 应有 Object.assign(form, defaultForm()) 重置动作`);
    assert.ok(markAt !== -1, `${f} 的 resetForm 应复位脏基线（markFormClean）`);
    assert.ok(
      markAt > resetAt,
      `${f} 的 resetForm 必须「先重置表单、后 markFormClean()」——记在前面会把本轮填写值记成基线，` +
        `重置后 isDirty 反而为 true，用户提交成功后仍被问「确定放弃吗」`
    );
  }
});

/**
 * 脏快照里不得放「界面状态」（2026-12-24）。
 *
 * ## 现象（2026-12-24 用户实测）
 *
 * 自选页 → 导入 → 「AI 批量导入」：点开弹窗后把「上传图片」切到「粘贴文本」，
 * 一个字都没输，点关闭必弹「已输入内容，确定放弃吗？」。用户的原话是
 * 「明明只是看了一下，你不让我关」。
 *
 * ## 根因
 *
 * `OcrImportModal` 的脏快照里列了 `tab: activeTab.value`。切 tab **不丢任何数据**
 * （两个面板的内容都留在各自的 ref 里），把它算成改动纯粹是噪音。
 *
 * ## 判据为什么盯「快照里有哪些键」而不是「有没有弹框」
 *
 * 弹框是否出现依赖运行时交互，静态守门抓不到；而「快照是否含界面状态」是源码事实。
 * 同时必须断言**输入内容仍在快照里**——否则「把快照删空」这种假修复也能过，守卫就空转了。
 */
test("2026-12-24：脏快照只放用户输入，tab 等界面状态不得进快照", () => {
  const t = stripComments(
    readFileSync(
      join(process.cwd(), "frontend/src/components/QuickEntry/OcrImportModal.vue"),
      "utf8"
    )
  );
  const m = t.match(/useFormDirty\(\(\) => \(\{[\s\S]*?\}\)\)/);
  assert.ok(m, "OcrImportModal 应用 useFormDirty 声明脏快照");
  assert.doesNotMatch(
    m[0],
    /\btab\s*:/,
    "tab 是界面状态：切入口不丢数据，算进快照会让「点开看了看」也被拦"
  );
  // 反向保护：真正会丢的输入必须还在快照里
  assert.match(m[0], /\btext\s*:/, "已粘贴的文本必须在快照里");
  assert.match(m[0], /\bfile\s*:/, "已选的图片必须在快照里");
});

/**
 * 程序化写入的默认值必须重记基线（2026-12-24 第二形态）。
 *
 * `BuyForm` / `SellForm` 的默认账户 watcher 是 `immediate` 的，跑在
 * `useFormDirtySnapshot` 记基线**之后**：只写值不重记基线，手动记账页一打开就是脏的
 * ——用户切一下操作类型 / 离开页面就被问「记账表单已填写，确定放弃吗？」，
 * 而他一个字都没填（`useOpTypeSwitch` 的注释把这种情形叫「莫名其妙的确认框」）。
 *
 * `SellForm` 那一侧先 `clearFormData()`（nextTick 里整体重置），重置动作结束时
 * 必须自己重记基线；顺序反过来（先记基线后重置）就是 #1853 那个坑的复刻。
 */
test("2026-12-24：程序化默认值写入后必须重记基线（否则页面一打开就是脏的）", () => {
  // 判据收在 composable 里：两个表单各自写一遍 immediate watcher 是最初的形态，
  // 但同一段语义写两遍就会漂移（一处记得重记基线、一处置之不理）。
  const sync = stripComments(
    readFileSync(
      join(
        process.cwd(),
        "frontend/src/components/QuickEntry/composables/useDefaultLedgerSync.ts"
      ),
      "utf8"
    )
  );
  assert.match(sync, /immediate: true/, "默认账户必须在挂载时立即生效（否则表单是空账户）");
  assert.match(
    sync,
    /const pristine = !opts\.isDirty\(\)/,
    "必须先判断表单是否仍干净，再决定要不要重记基线"
  );
  assert.match(
    sync,
    /if \(pristine\) opts\.markClean\(\)/,
    "程序化写入默认账户后必须重记基线，否则手动记账页一打开就是脏的"
  );

  // 两个宿主都必须真的接线（只把 composable 写出来没人调，等于没修）
  for (const f of ["BuyForm.vue", "SellForm.vue"]) {
    const t = stripComments(
      readFileSync(
        join(process.cwd(), "frontend/src/components/QuickEntry", f),
        "utf8"
      )
    );
    assert.match(t, /useDefaultLedgerSync\(/, `${f} 必须接上 useDefaultLedgerSync`);
  }

  // SellForm 那一侧先 clearFormData（nextTick 里整体重置）⇒ 重置动作结束时自己重记基线，
  // 且必须「先重置、后 markFormClean()」——反了就是重置本身被判成用户编辑（#1853 同款）
  const actions = stripComments(
    readFileSync(
      join(
        process.cwd(),
        "frontend/src/components/QuickEntry/composables/useSellFormActions.ts"
      ),
      "utf8"
    )
  );
  const body = extractFunctionBody(actions, "clearFormData");
  assert.ok(body, "useSellFormActions 应有 function clearFormData");
  const resetAt = body.search(/Object\.assign\(\s*form/);
  const cleanAt = body.search(/markFormClean\(\)/);
  assert.ok(resetAt !== -1, "clearFormData 应把表单重置成默认值");
  assert.ok(cleanAt !== -1, "clearFormData 重置完必须重记脏基线");
  assert.ok(cleanAt > resetAt, "必须「先重置、后 markFormClean()」");
});

/**
 * 快照序列化必须只有一份实现、且两边都走它（2026-12-24 第三形态）。
 *
 * 归一化（`null` / `undefined` / `""` 等价、去首尾空白、对象键序无关）只要有一侧漏了，
 * 比较就退化成「原始 JSON 比文本」，前面所有修复都会被绕过去——而且症状是静默的：
 * 不报错、只是又开始弹「确定放弃吗」。
 */
test("2026-12-24：脏基线的序列化必须走 toSnapshotJson（归一化不许只做一半）", () => {
  const guard = stripComments(
    readFileSync(
      join(process.cwd(), "frontend/src/composables/useUnsavedChangesGuard.ts"),
      "utf8"
    )
  );
  const form = stripComments(
    readFileSync(
      join(process.cwd(), "frontend/src/composables/useFormDirtySnapshot.ts"),
      "utf8"
    )
  );
  for (const [name, src] of [
    ["useUnsavedChangesGuard.ts", guard],
    ["useFormDirtySnapshot.ts", form]
  ]) {
    assert.match(
      src,
      /toSnapshotJson\(/,
      `${name} 必须走 toSnapshotJson 记基线 / 比当前值`
    );
    assert.doesNotMatch(
      src,
      /JSON\.stringify\(\s*(getValue\(\)|readSnapshot\(\)|form\.value)/,
      `${name} 不得直接 JSON.stringify 表单值——归一化只做一半等于没做`
    );
  }
});
