# 对账工作台首屏一致性改造方案（待评审）

- 日期：2026-12-21
- 状态：**方案稿，待用户拍板**；未写代码、未建分支。
- 来源：用户 7 条 UI 不满 + 截图 `clipboard-2026-12-21T14-26-20-797Z-5b8594f6.jpg`（388×1920，分辨率不足以读小字，结论以代码为准）。
- 前置评审稿：`recon-workbench-ux-density-design-2026-12-21.md`（已落地，§6 规定「用户新定调」才允许重开）——本次用户明确提出不满，构成该条新状况。

---

## 0. 一句话结论

7 条不是 7 个 bug，是**同一笔技术债**：对账中心近两个月累加式加面板，每个区块各自实现了一套「标题 + 说明 + 按钮 + 折叠」的私有样式与交互，从来没有共享卡片原语。改造方向不是逐处打补丁，而是**先立一张统一卡片壳，再把首屏四个只读线索收敛进去**。

关于用户问的「分红这块能不能和其他放一起」——我的独立判断是：**能，且应该并入现有三类任务，不新开一组**。理由见 §1。

---

## 1. 独立评估：分红缺买入流水，归类还是拆分？

### 1.1 现有任务契约

`constants/reconTasks.ts` 的三类财务动作：

| key | label | what | 现有归属 |
|---|---|---|---|
| `verify` | 核对差异 | 份额不一致 / 重复记账 | DOMAIN_TO_TASK: A/B/D |
| `supplement` | 补记缺漏 | 账上少记一笔，按交割单补上 | C/E |
| `repair` | 修正数据 | 缺字段或缺归属，补全后挂回 | F/G |

注意该文件头部明确写了「从四类砍到三类」的历史——**新增第四类任务是逆设计意图的**，除非语义真的独立。

### 1.2 分红线的语义对齐

`DividendEvidenceItem.remedy.action`（`api/reconciliation.ts:1653`）只有两个取值：

- `add_buy_flow`（no_buy_flow）→ 账上少记一笔带份额的买入 → **就是 supplement「补记缺漏」**，逐字对应。
- `recompute`（dividend_before_buy）→ 分红记错了要按真实持有重记 → **就是 repair「修正数据」**（金额记错属数据错）。

结论：分红线**不需要第四类**。它踩的是 supplement + repair 两类，现有分类完全装得下。新开「分红记账」组只会让 judge 段的 chips 多一类、让用户多学一个概念，与用户「减少区块、语义统一」的诉求相反。

### 1.3 但要正视一个真实障碍

分红线有几个「不像普通待办」的特征，这是当初评审稿 §3.3 不合并的真实原因，不能假装不存在：

1. **写路径独立**：`recomputeDividendEvidence` / `undoDividendRecompute`（`useWorkbenchDomains.ts:381/432`），不进 `ReconItemAction` 的 supplement/recompute/ignore 那套 emit。
2. **聚合粒度**：按 `position_id` 聚合多笔分红，不是单条流水。
3. **有撤销**：「撤销上次重算」是队列其他项没有的动作。

这三点决定「并入」不是改个渲染那么简单，但都属**工程适配**，不是语义冲突。适配方案见 §2.1。

### 1.4 判断汇总

| 方案 | 语义 | 用户目标 | 工程量 | 结论 |
|---|---|---|---|---|
| 并入现有三类 | ✅ 逐字对齐 supplement/repair | ✅ 少一个区块、少一类概念 | 中（要接写路径） | **推荐** |
| 新开一组任务 | ❌ 逆「四类砍三类」设计 | ❌ 多一个 chip | 中 | 否决 |
| 保留独立面板+下拉 | —— | ❌ 用户已明确不满意 | 低 | 否决 |

---

## 2. 逐条改造方案

### 2.1 分红线并入待办队列（第 2 条 + 第 1.3 障碍）

**目标**：删掉 `DividendBuyEvidencePanel` 独立区块和它的 `open` 下拉，把每条分红证据变成一条普通待办卡片。

**做法**：

1. `ReconQueueSource`（`utils/reconQueue.ts:127-135`）加一个 `dividendEvidence: DividendEvidenceItem[]` 字段；`index.vue` 的 `queueSource` computed 接上 `dividendEvidenceItems`。
2. 在 `reconQueue.ts` 加 `dividendEvidenceItem(row)` 构建函数，按 `remedy.action` 定 task：
   - `add_buy_flow` → `task: "supplement"`，`actionLabel: "补买入流水"`
   - `recompute` → `task: "repair"`，`actionLabel: "重算分红"`
   - `state: "judge"`（都要人先看一眼流水再决定）
   - title 走 `reconGroupTitle(symbol, name)`，不手写；facts 只放「N 笔分红 / 首笔分红日」这类数字，不放整段自然语言。
3. `ReconQueuePayload` 加 `{ kind: "dividend"; row: DividendEvidenceItem }`。
4. `ReconQueueDetail` / `ReconItemAction` 认识这个 kind：抽屉里复用 `ReconInvestmentTrail` 看流水；动作区给「补买入流水 / 重算 / 撤销上次重算」三个 emit，接到页面已有的 `openTrailDrawer` / `recomputeDividend` / `undoDividendRecompute`。**这三个 API 全部已存在，零后端改动。**
5. 从 `index.vue:49-57` 删掉面板挂载，从 `useWorkbenchDomains` 的对外暴露里保留数据加载（队列要用），不再单独给面板传 busyIds。

**验收判据**：分红项出现在「补记缺漏」和「修正数据」两个 chip 下；点开抽屉能看流水、能重算、能撤销；首屏不再有「N 只持仓的分红缺买入流水」这条独立折叠条。

### 2.2 立统一卡片壳（第 1 / 4 / 5 / 6 条）

**目标**：首屏所有「只读线索 + 待办」共用一个视觉壳、一套按钮落位、一种产品名展示。

**复用而非新建**：项目已有 `CardBlock`（`frontend/src/components/CardBlock/index.vue`，文档明确「强制复用」）和 `SoftBanner`（variant 配色 + actions 槽，已有 `guard_soft_banner` 守卫）。

**做法**：

1. 首屏四个区块（`ReconActionHero` / `ReconDraftSummary` / `ShareIntegrityPanel` / `BondConversionPanel`）统一包进 `CardBlock`；分红并入队列后不再单独成块。
2. 折叠条按钮统一用一个新组件 `Recon线索折叠条`（内部：标题 + 右侧「去核对/收起」文字链），`ShareIntegrityPanel` 和 `BondConversionPanel` 都换用它，消掉 `.share-integrity__toggle` / `.bond-conv__toggle` 两份私有样式。
3. 所有 el-button 统一 `size="small"`，主行动一律 `type="primary"`、次级一律 `plain`；页头胶囊（`PageHeaderBar:195`，999px 圆角）与 action 按钮形态差异属**全站页头规范**，本轮不动 `PageHeaderBar`（它服务于所有页面，改它是越界）。「左边更圆润、右边另一种形态」的观感在此约束下通过让操作槽只用 el-button 来收敛，不改全局组件。
4. 按钮落位：卡片 footer 统一 `justify-content: space-between`，主按钮右下角；描述压到 1 行、事实压到 1 行、按钮 1 行 → 每张卡 3 行（对应用户第 4 条「四行改三行」）。
5. **流水不进卡片，只进抽屉**（用户 2026-12-21 晚追加，推翻本节初稿第 5 条）：
   - 问题实证：`ShareIntegrityPanel.vue:84-94` 把 `item.adjustment_txns` 全量内联成 `<ul><li>`；后端 `position_share_audit.py:269-296` 的 `_adjustment_txns` 用 `.all()` **无 limit**——一个持仓几十笔对账补录就是几十行，全铺在展开卡片里（截图实测 4 笔已占满一屏）。初稿写"换成 TransactionTable"是**假修复**：换了组件形态，仍然内联展开，没解决密度问题。
   - 正确做法：卡片里**一条流水都不渲染**。只保留 `含 N 笔对账补录` 这个 tag（`:48-54`）+ 数字诊断 + `remedy.hint`；流水统一收进**已有**的 `ReconTrailDrawer`（今天 `9a9b35cff` 刚加，内部复用 `ReconInvestmentTrail` → `TransactionTable`，自带行内编辑/删除），点"去核对补录流水"开抽屉看。
   - 分红面板、待办详情同理：卡片/列表只给诊断数字与计数，流水一律抽屉内看，不在卡片内铺行。
   - **零后端改动**：抽屉链路已存在，只是删掉卡片内的 `<ul>` 渲染；不承担"表形态统一"的伪目标，承担"信息分层"的真目标（评审稿 §2.1：列表要密度、抽屉要完整）。

**验收判据**：首屏无第二种卡片边框/底色/圆角；所有 el-button 同 size 同圆角；卡片 footer 主按钮都在右下；**展开卡片内零流水行**（无论几笔），流水只在抽屉的 `TransactionTable` 出现。

### 2.3 提示信息简化 + 问号 tooltip（第 3 条）

**目标**：把整段自然语言换成「短标签 + hover 问号」。

**做法**：

1. `DividendBuyEvidencePanel` 的长描述（`:24-28`）随并入队列消失；说明文字移到筛选条 `ReconTaskBrief` 的一句话场景句里（已有机制）。
2. 卡片 facts 只留数字：「3 笔分红 · 首笔 2026-01-05」；不再出现「某产品有多少笔分红早于什么买入」完整句。
3. 问号图标用现成模式：`IconifyIconOffline icon="ep:question-filled"` + `el-tooltip`（`CategoryDescBar.vue:10`、`TableControls.vue:168` 已有）。完整口径放 tooltip，display 只显示短标签。
4. 份额面板 `ShareIntegrityPanel.vue:29-33` 同款处理（同一评审原则 §2.1）。

**验收判据**：卡片可见文字 ≤ 1 行诊断 + facts；hover 问号出完整口径；无整段自然语言常驻。

### 2.4 产品名统一走 ProductDisplay（第 7 条）

**目标**：所有产品名/代码用 `ProductDisplay`，不手写 span。

**做法**：

1. 分红卡片 title 用 `ProductDisplay`（`name` / `symbol`，`compact` 按表格密度定），不再手写 `reconGroupTitle` + `reconSymbolCode`（`DividendBuyEvidencePanel.vue:38-43` 是反面样例）。
2. **守卫约束**：`guard_recon_symbol_display.py` 规定模板里的 `.symbol` 必须经 `reconGroupTitle`/`reconSymbolCode`，`:symbol=` 组件 prop 传递不剔除但可加 `recon-symbol-allow` 放行整段标签。用 ProductDisplay 时必须在标签上加 `recon-symbol-allow` 注释（参考 `index.vue:155` 的 `ReconTrailDrawer` 写法），否则 CI 判红。
3. 全工作台普查：`reconGroupTitle`/`reconSymbolCode` 在模板里的手写点全部换成 ProductDisplay（脚本里的翻译函数保留，供 searchText 等非展示用途）。
4. 不要改 `ProductDisplay` 本身——它是全站唯一实现，改它影响所有页面。

**验收判据**：`python scripts/guard_recon_symbol_display.py` 绿；首屏产品名单元格 DOM 结构与持仓页一致。

---

## 3. 守卫与验证清单

- **三守卫只减不增**：`check_vue_size` / `check_view_thickness` / `guard_service_size`，必须与基线测试相等。
  - 新增卡片壳组件会把逻辑从页面抽出 ⇒ 页面行数下降，守卫绿。
- **`recon-symbol-allow`**：ProductDisplay 传 symbol 处按 §2.4 标注，跑 `guard_recon_symbol_display.py`。
- **回归网**：`utils/__tests__/reconQueue.spec.ts`、`composables/__tests__/useReconQueue.spec.ts`、`components/__tests__/trailDrawerWiring.spec.ts`、e2e `reconcile-workbench-head.spec.ts`。
- **回退探针**：改前先确认新用例在 base 必败（并入队列的 payload kind、ProductDisplay 判据、tooltip 判据）。
- **变异验证**：把判据变异回旧行为（恢复独立面板 / 恢复手写产品名），确认对应用例转红。
- **几何/实机**：用系统 Edge（`C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe`）截图对比首屏，确认区块数下降、按钮落位统一、卡片 3 行。
- **CI**：eslint + prettier + stylelint（禁裸 `font-size`）+ vue-tsc + 前端 e2e（断言含 pageerror）。

**本轮不碰**：后端、冻结文件、`PageHeaderBar` 全局组件、`ProductDisplay` 本体、批次下拉（评审稿 §3.4 已收口）。

---

## 4. 风险与回滚

| 风险 | 缓解 |
|---|---|
| 分红并入队列后写路径接错（见 §1.3） | 三个 API 已存在，只做 emit 接线；保留原面板文件不删，改用 `v-if` feature flag 开关，出问题一行切回 |
| 首屏区块合并动到别的页面 | 卡片壳复用 CardBlock，不改全局样式；改动仅落在 reconcile-workbench 目录 |
| 守卫假绿（中文/CRLF/变异静默 no-op） | 变异用 Edit 工具做，确认落盘后再跑；三守卫带 `--baseline` 比对 |
| 评审稿 §6 说「不再逐处重新决策」 | 本次用户明确不满 = §6.4「用户新定调」，重开合法；本方案评审通过后同样写死判据 |

**回滚点**：改动前在 worktree 打 tag `pre-unify-2026-12-21`；feature flag 一行切回独立面板；最坏 `git reset --hard` 到该 tag（worktree 内操作，不碰主仓）。

---

## 5. 待用户拍板

1. **§1.4 结论**：分红并入现有 supplement/repair（推荐）——是否同意？
2. **§2.2 页头约束**：不改 `PageHeaderBar` 全局组件（它服务所有页面），只收敛本页 action 槽按钮形态——是否接受？
3. 拍板后进 worktree 实施，跑门禁，按用户惯例自动开 PR 合 dev。

---

## 6. Design 评审补充（2026-12-21 晚，用户追加第 8 条）

### 6.1 用户新增不满

「导入交割单」按钮也没必要新起一行——web 上右侧明明放得下，且更顺手；质疑「为什么总喜欢一个按钮占一行」。

### 6.2 用设计系统判据核对 8 条

| # | 现象 | design.md / components.md 判据 | 判定 |
|---|---|---|---|
| 1 | 按钮形态不一 | Shapes `design.md:406-411`：按钮 `--radius-sm`(6px)、胶囊 `--radius-pill`(9999px) 只给 Badge/Tag/分段/状态徽章 | 「数据胶囊(999px) + 主按钮(6px)」两者本属不同族，但视觉重量冲突；统一为「状态 vs 操作」两族各自一致 |
| 2 | 分红独立下拉 | `components.md:316,321` CardBlock 强制复用；对账 v2 §3.1「队列→抽屉，不再下方展开」 | 原地展开是 v2 已收口决策的倒退 |
| 3 | 提示整段自然语言 | `design.md:781-793` Tooltip 按长度选载体、禁一行塞长说明、≤48 字深色气泡 | 用户诉求与设计系统**完全一致**，代码违反 |
| 4 | 按钮新起一行 | `design.md:649-662,672` 按钮层级词汇（主/次/文本/软按钮） | 用换行表达降级 = 绕过层级词汇表 |
| 5 | 上面样式不一 | `components.md:316,321` 区块卡必须走 CardBlock | 四面板各写边框/底色/左边线，违反强制复用 |
| 6 | 流水三套形态 + 卡片内全量展开 | 对账 v2 §3.1「队列→抽屉，不再下方展开」；评审稿 §2.1「列表要密度、抽屉要完整」；`components.md:20` | 三套实现违反；`adjustment_txns.all()` 无 limit 铺进卡片是密度事故 |
| 7 | 产品名手写 | `components.md:20,455` ProductDisplay 全站唯一产品列 | 手写 `reconGroupTitle`+`reconSymbolCode` 违反 |
| 8 | 导入按钮换行 | `ReconActionHero.vue:113-118` `__main` 本就是 flex-wrap 同行；`:148-153` `__shortcuts` 却独立 margin-top | 组件内部自相矛盾 |

### 6.3 「为什么总新起一行」的根因（第一性原理）

1. **换行是表达层级最贵、也最省事的方式。** 想表达「这是次要操作」，最省事就是另起一行——不必组合字重/颜色/尺寸。`design.md:649-662` 已给完整层级词汇（主/次/文本/软按钮、`:672` 软按钮原则），换行等于绕开这套词汇。
2. **保险式布局。** 怕窄屏挤压就无条件 `margin-top` 换行，而不是让 flex-wrap 在窄屏自然折。这与 `design.md:432-436`「源序即语义、别用结构性 hack 代替声明式自适应」是同类错误。

### 6.4 对 §2.2 的修正

`ReconActionHero` 在桌面档（`--layout-content-width` 内）CTA + 导入文字链 + 判断链接三者同一行，只有窄屏交给 flex-wrap 自然折行。**删除 `__shortcuts` 的独立块 + margin-top**，把导入文字链并入 `__main` 末尾；按钮层级用文本按钮/软按钮表达，不靠换行。卡片 footer 同理（第 4 条）。

### 6.5 拍板项追加

第 4 项：是否接受「所有次级操作改为同行文本/软按钮、窄屏靠 flex-wrap 自然折」这一统一规则（覆盖第 4、8 两条）。

---

## 7. 抽屉流水最终决定（2026-12-21 晚，用户已拍板「按这个做」）

- **不做页码翻页**：符合用户习惯与评审稿 §2.1「抽屉要完整、列表要密度」；抽屉有独立滚动，40 行可接受。
- **修 50 笔静默截断**：`ReconInvestmentTrail.vue:147-152` 写死 `per_page:50, page:1`，第 51 笔往后看不到——改为「加载更多」按钮（或滚动加载），接后端已有的 `total`（`ledgers/views.py:494` 的 `get_transactions_paginated` 返回 `(items, total)`，前端 API 已收 `page` 参数）。
- **保留抽屉独立滚动**：不在卡片内铺流水行（§2.2 第 5 条），流水只在抽屉出现。

#### ⚠️ 实施实证修正（2026-12-21）：「只看补录筛选」零后端改动做不了，暂缓

方案拍板时假设「流水数据已带 `source`」，**实测为假**：
- 后端 `ledger_service.py:639-660` 的 `get_transactions_paginated` 序列化 items **无 `source` 字段**；
- 前端 `TransactionTable/model.ts:21` 的 `TransactionRow` 也无 `source`；
- `search` 参数只按产品名/代码模糊匹配（`:622-624`），不支持按来源过滤。
- 带 `source=reconciliation_adjustment` 的只是份额面板旁证 `adjustment_txns`（`position_share_audit.py`），是另一条数据链。

**决策**：筛选若要落地必须改后端序列化（加 `source` 下发 + 查询参数），违背本轮「零后端改动」拍板 ⇒ **本轮不做筛选**，只做「加载更多」修 50 笔截断。筛选另开卡（后端改动需单独评审）。抽屉保留独立滚动 + 搜索框（现有能力），核对场景的收敛靠用户滚动/搜索，不靠新增筛选控件。
